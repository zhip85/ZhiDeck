# T-122 备份与恢复

**版本**：V1.0（生产门禁）　**依赖**：T-121、T-124　**PRD**：NFR-013、technical-plan 第 7 节

## 范围

1. PostgreSQL：基础备份 + WAL 归档（选 pgBackRest 或 WAL-G，开工时确定并锁版本），RPO ≤ 15 分钟；备份保留 30 天；备份加密并存放于对象存储独立前缀/桶。
2. 恢复：时间点恢复脚本与 Runbook，RTO ≤ 4 小时；季度演练流程与记录模板。
3. 第三方引擎：Dify、Langfuse 为云服务，不在 BeeWork 备份范围；提供“从 BeeWork 业务数据重建”的任务（重新创建知识引擎 dataset 并重新上传文档、重新同步 LiteLLM team/key/deployment），作为灾难恢复步骤。
4. 一次完整演练：在空环境中恢复到指定时间点，跑一遍冒烟测试，记录实际 RPO/RTO 到 development-status。

## 验收标准

- [x] 演练记录与 Runbook 提交到 `docs/ops/`；重建任务有测试。

## 完成情况

> 以下内容只追加、不得覆盖或删除以往轮次。阶段结束时由执行该阶段的 Agent 按第 1、2、3……轮追加记录，并同步更新看板状态。

## 完成记录

- **选型**：WAL-G v3.0.9（单二进制、原生 S3 兼容、libsodium 加密）；镜像 `ops/backup/Dockerfile`（Debian 的 `postgres` + WAL-G，二进制由 `fetch-walg.sh` 下载并校验和后复制进去，构建不联网）。基础备份 `backup.sh`（含 30 天保留），时间点恢复 `restore.sh`，整套演练 `drill.sh`。
- **文档**：`docs/ops/backup-restore.md`（范围、选型、启用、Runbook、第三方引擎重建、季度演练、已知限制），`docs/ops/drill-template.md`，`docs/ops/drills/2026-11-15-local-docker.md`。
- **重建任务**：`backend/src/beework/recovery.py`（Worker 任务 `recovery.rebuild_external`）+ `scripts/dr_admin.py plan|rebuild [租户]`。检查网关团队 / 密钥与知识引擎数据集是否还在，只为缺的排队重建（`LiteLLMClient.team_exists / key_works` 为新增）。`test_recovery.py` 12 项（健康系统不拆、丢团队、丢密钥、封禁的密钥保留、无法解密的密钥、引擎丢数据集、只丢一个、dry run、单租户、网关不可达重试、未配置跳过）。
- **演练结果（本机 Docker，postgres:16，本地文件存储）**：时间点恢复与恢复到最新都通过，迁移在 head，应用冒烟通过，备份加密通过，**实测 RPO 120 秒**（`archive_timeout` 300 秒）；恢复 7 秒但数据量只有 388 MB。
- **没有验证的（务必留意）**：
  1. **RTO ≤ 4 小时未证明**——需要生产数据量和真实对象存储再演练。
  2. **S3 / 境内对象存储路径没有连过真实存储**。
  3. 演练用的是 PostgreSQL 16，生产镜像默认 17（拉取失败），17 上的演练待补。
  4. `dr_admin.py` 没有对真实 Dify 演练，只有假网关与假引擎的测试；新增的 `team_exists` / `key_works` 已在真实开发 LiteLLM 上验证（含被封禁的密钥）。
  5. 日常调度、告警、`env_file` 接入依赖 T-124（部署）。

## 验收记录（2026-11-15，部分验收）

**已验收**（有测试或真实演练记录）：
- WAL-G 基础备份 + WAL 归档 + libsodium 加密；时间点恢复与恢复到最新、迁移状态、应用冒烟、备份加密（金丝雀与错误密钥）在本机 Docker 演练通过；实测 RPO 120 秒（≤ 15 分钟）。
- 保留策略（删除过期备份、保留较新备份）手工验证；`restore.sh` 按完成时间选基础备份（审查中发现并修复，已重跑演练）。
- 运维手册、演练模板与本次演练记录已在 `docs/ops/`；第三方引擎重建任务 12 项测试，网关探测方法已对真实 LiteLLM 验证。

**未验收，拆到 T-174**：RTO ≤ 4 小时（需生产量级数据）、真实 S3 / 境内对象存储、PostgreSQL 17、对真实 Dify 的重建演练、日常调度与告警接入（需 T-124）。
