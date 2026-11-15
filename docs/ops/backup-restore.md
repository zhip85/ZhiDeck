# 备份与恢复（T-122）

目标：**RPO ≤ 15 分钟，RTO ≤ 4 小时，备份保留 30 天，备份加密**（NFR-013）。适用于 PostgreSQL 主库；Dify、Langfuse 是云服务，不在 BeeWork 备份范围，灾难后从 BeeWork 业务数据重建（第 5 节）。

## 1. 备份什么、不备份什么

| 数据 | 在哪里 | 怎么保护 |
|---|---|---|
| 业务数据（租户、智能体、版本、会话、审计、任务队列……） | PostgreSQL | **本文：基础备份 + WAL 归档（WAL-G）** |
| 上传的原始文件（知识库文档、技能包） | 对象存储（T-121） | 对象存储自身的版本控制 / 跨区域复制；**重建知识引擎要靠这些原文件**，必须与数据库同等对待 |
| 密钥材料（`MODEL_CREDENTIALS_SECRET`、KMS 主密钥、`AUTH_SECRET`） | 环境变量 / Vault | 单独保管在密钥管理系统并有离线副本；**没有它们，恢复出来的库里的密文打不开**（见 `docs/kms-operations.md`） |
| AI 网关（LiteLLM）团队 / 密钥 / 部署 | LiteLLM 自己的库 | 不备份，从 BeeWork 数据重建（第 5 节） |
| 知识引擎数据集（Dify / RAGFlow） | 引擎自己的库 | 不备份，从原文件重建（第 5 节） |
| Langfuse 追踪 | Langfuse | 观测数据，不恢复 |
| 备份加密密钥（`WALG_LIBSODIUM_KEY`） | 密钥管理系统 + 离线副本 | **丢了就没有任何备份可读**；与备份存放在不同的地方 |

## 2. 方案与选型

- **WAL-G v3.0.9**（锁版本，二进制校验和写在 `ops/backup/fetch-walg.sh`）。选它而不是 pgBackRest：单个静态二进制、原生支持任意 S3 兼容存储（境内对象存储可直接用）、`libsodium` 客户端加密内置、容器里不需要额外守护进程。代价：功能比 pgBackRest 少（没有内置的备份校验报告），所以季度演练必须真的恢复一次。
- **基础备份**每天一次（`ops/backup/backup.sh`），**WAL 持续归档**：段写满或每 `archive_timeout = 300` 秒归档一次，所以最坏丢失 ≈ 5 分钟的更改 + 上传时间，满足 RPO ≤ 15 分钟（演练实测 120 秒）。
- **保留 30 天**：`backup.sh` 删除 30 天前的基础备份和它们专属的 WAL（已在本地演练环境手工验证：有两份备份时，截止时间之前的那份被删除、之后的保留；没有可删的备份时命令成功退出）。
- **加密**：WAL-G 在数据离开数据库服务器之前用 `WALG_LIBSODIUM_KEY` 加密；存储里是密文。
- **独立位置**：用单独的桶 / 前缀（`WALG_S3_PREFIX`），**应用自己的凭据不能读也不能删**；备份任务的账号只对这个前缀有读、写和删除权限（`backup.sh` 要删除过期备份），不给桶的其他管理权限；开启对象存储的版本控制与删除保护作为误删的最后防线。
- **镜像**：`ops/backup/Dockerfile` 基于 Debian 的 `postgres:17` + WAL-G。**不能用本地开发的 alpine 镜像**：WAL-G 是 glibc 构建，而且 PostgreSQL 数据目录不能在 musl 与 glibc 之间搬（排序规则不同，文本索引会失效）。生产库从一开始就用这个镜像。

## 3. 启用备份

1. 构建镜像：`cd ops/backup && ./fetch-walg.sh && docker build --build-arg PG_VERSION=17 -t beework-postgres-walg:17 .`（GitHub 不通时先设置 `https_proxy`）。
2. 复制 `ops/backup/wal-g.env.example` 为不入库的环境文件，填好存储位置、访问凭据和 `WALG_LIBSODIUM_KEY`（`openssl rand -hex 32`），作为 postgres 容器的 `env_file`。
3. **新集群**：镜像第一次初始化时自动在 `postgresql.conf` 里加一行 `include '/etc/postgresql/backup.conf'`（`10-enable-backup.sh`）。**已有集群**：手工加这一行，重启 PostgreSQL。`postgresql.backup.conf` 打开 `archive_mode`，设置 `archive_command = 'wal-g wal-push %p'` 和 `archive_timeout = 300`。
4. 每天调度一次 `docker compose exec -u postgres postgres /backup/backup.sh`（部署任务 T-124 把它放进调度器）。
5. 告警：`wal-g backup-list` 最新一条超过 26 小时，或归档失败（PostgreSQL 日志出现 `archive command failed`，`pg_stat_archiver.failed_count` 增长）都要报警；归档失败不处理，磁盘会被 WAL 撑满。

## 4. 恢复（Runbook）

**判断**：先问清楚是哪一种事故——

| 事故 | 做法 |
|---|---|
| 主库机器 / 磁盘丢了 | 恢复到最新（`latest`） |
| 误删 / 误改了数据（比如有人删了租户） | 恢复到出事**之前**的时间点，到**另一台**机器，把需要的数据导回线上，不要直接顶替线上库 |
| 某个版本的迁移弄坏了库 | 恢复到迁移**之前**的时间点 |

**步骤**（在一台干净的机器上，用同一个镜像、同样的 `WALG_*` 环境变量和同一个 `WALG_LIBSODIUM_KEY`）：

1. 停止应用与 Worker（`api`、`worker`），避免它们写入一个错的库。
2. 准备**空**的数据目录 / 卷，属主 `postgres`。
3. 运行恢复脚本（以 `postgres` 用户）：
   - 最新：`/backup/restore.sh latest`
   - 时间点：`/backup/restore.sh "2026-11-15 14:20:00+00"`（**写上时区**）
   脚本会选出目标时间之前最近一次完成的基础备份，取回，并让数据库启动时重放 WAL 到目标，然后开放写入。它把 `archive_mode` 关掉，**恢复出来的库在你确认之前不会往原来的备份位置写 WAL**。
4. 启动 PostgreSQL，等到 `select pg_is_in_recovery()` 返回 `f`。
5. 冒烟检查：`alembic current` 等于代码里的最新迁移；应用起来后 `/health/ready` 正常、能登录；抽查最近的业务数据（最新的会话、最近发布的版本）。
6. 把应用指向恢复出来的库，启动 API 和 Worker。
7. **重建外部系统**（第 5 节）。
8. 重新打开归档（去掉 `archive_mode = off`，重启），**立刻做一次新的基础备份**（`backup.sh`）；旧时间线的 WAL 不能再用来恢复新库之后的数据。
9. 写事故记录：事故时间、恢复目标、实际 RPO / RTO、原因与改进。

**别做的事**：不要在原备份位置上恢复出来的库里直接开启归档（时间线会混）；不要用 alpine 镜像恢复；不要凭印象选时间点——先在另一台机器上恢复、检查数据对不对，再决定是否上线。

## 5. 重建第三方引擎（灾难恢复的一步）

数据库恢复以后，AI 网关和知识引擎里的状态可能是空的、旧的，或者完好。运行：

```
docker compose exec api python /app/scripts/dr_admin.py plan        # 只检查，不改动
docker compose exec api python /app/scripts/dr_admin.py rebuild     # 把缺的排进队列，由 Worker 执行
docker compose exec api python /app/scripts/dr_admin.py rebuild <租户ID>   # 只重建一个租户
```

它做什么（`backend/src/beework/recovery.py`，Worker 任务 `recovery.rebuild_external`）：

- **AI 网关**：重新同步所有模型部署；对每个租户环境检查网关里的团队是否还在、保存的密钥网关是否还认。团队丢了就建新团队和新密钥；只丢了密钥就换新密钥；两者都在就只重新同步允许的模型列表。**故意被封禁的密钥会保留**，不会被当作丢失。
- **知识引擎**：对每个知识库检查引擎里是否还有对应数据集；缺了就新建数据集、把已保存的原始文件全部重新排队解析（走已有的“重建索引”流程，旧数据集已不存在，删除会被忽略）。
- **幂等**：对完好的系统再跑一次，只会重新同步，不会拆掉任何东西；中途失败重跑即可。
- 引擎或网关连不上时，命令返回非 0，任务会按队列的退避重试；它**不会**把连不上当作“数据丢了”去重建。
- 前提：**原始文件在对象存储里还在**，且 KMS / 密钥材料与恢复出来的库配套。原文件丢了的文档会留在失败状态，需要用户重新上传。
- 不重建：Langfuse 追踪（观测数据）。

## 6. 季度演练

每个季度（以及每次升级 PostgreSQL 大版本、更换备份存储或 WAL-G 版本之后）做一次，**由不是上次执行者的人做**，目的是证明备份真的能恢复、Runbook 真的能照着做。

1. 在一台一次性机器上，用与生产相同的镜像和 `WALG_*`（只读的备份凭据）执行第 4 节，目标选“最近 24 小时内的某个时刻”。
2. 脚本化的整套流程：`ops/backup/drill.sh`（在本机用 Docker 起一个临时库，走完 备份 → 破坏 → 时间点恢复 → 不干净关机后的最新恢复 → 冒烟检查，并输出记录）。**生产演练要用真实的备份存储再做一遍，不能只靠这个脚本。**
3. 计时并记录：基础备份耗时、恢复耗时（取回 + 重放 + 就绪）、数据丢失窗口、冒烟检查结果、遇到的问题。**RTO 会随数据量线性增长**：把演练里的数据量与恢复耗时换算成吞吐，再推算生产数据量的 RTO，超过 4 小时就要改架构（并行下载、更快的存储、从流复制备库切换）。
4. 记录模板：`docs/ops/drill-template.md`；填好的放 `docs/ops/drills/`。
5. 演练发现的问题当作缺陷，登记任务并跟踪到关闭。

## 7. 已知限制（如实记录）

- **RTO ≤ 4 小时尚未证明**：2026-11-15 的演练只有 388 MB 且可压缩的数据，恢复 7 秒，不能外推。必须在生产数据量和真实对象存储上再演练（见 `docs/ops/drills/2026-11-15-local-docker.md`）。
- 备份存储目前只用**本地文件目录**验证过（`WALG_FILE_PREFIX`，注意它要普通路径而不是 `file://` URL，目录要先存在）；**S3 / 境内对象存储路径配置已写好但没有连过真实存储**。上线前必须用真实桶做一次演练。
- 本地演练用的是 `postgres:16`（拉取 `postgres:17` 时 Docker Hub 不通）；WAL-G 对各大版本行为一致，但**用 17 做演练仍待补**。
- 云服务（Dify / Langfuse）的备份由服务商负责；我们没有验证它们的 RPO / RTO。
- 部署任务（T-124）还没做：备份的日常调度、告警规则、`env_file` 的接入由它落地。
