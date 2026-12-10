# B-1 ZhiDeck Python 包改名

将 `backend/src/beework/` 迁到 `backend/src/zhideck/`，同步导入、动态模块引用、启动入口和源码路径。依据为《BeeWork → ZhiDeck 改名影响清单》的 B-1 条。

保留运行环境与对外契约中的既有标识，包括数据库配置、环境变量、Cookie、浏览器存储键、指标、日志上下文、评测追踪字段、Webhook、Widget、既有迁移以及 Helm Chart 和镜像的名称。

验收要求为 Ruff、PostgreSQL 迁移及后端全量测试、前端 tsc/lint/build、网关端到端检查全部通过。使用隔离测试环境，任务分支仅本地提交。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex / GPT-6
- 日期：2026-12-10
- 结论：阻塞，分支改动保留，未提交。
- 记录：包及调用入口已更名。Ruff、前端四项检查、PostgreSQL 迁移链通过。隔离 LiteLLM 在网关连通性检查时不可达，随后确认容器已退出，后端全量测试中止。


### 第 2 轮

- 阶段：收尾验证
- 执行者：Codex / GPT-6
- 日期：2026-12-10
- 结论：转待验收。按本轮执行单本地提交，网关 E2E 标记「未验（环境）」。
- 记录：包目录、导入及启动入口复核通过。隔离 PostgreSQL 迁移和 schema 检查 4/4。后端分组复验通过全部 2,375 项（2,374 项同组和 1 项原样单跑），零失败和跳过。此前三轮单进程全量每轮通过 2,374 项，年度概览 P95 超过 500 ms。单跑年度概览和报表 P95 为 66.4 和 89.6 ms。
- 网关：改名分支与未改名的独立 `origin/main` 工作树（`41bb4fd`）使用同一隔离配置和固定镜像重跑 `scripts/check_gateway_e2e.py`。两边首项均报 `ConnectError`，通过 0 项，脚本退出 1。Docker 内核确认两边均为全局 OOM，LiteLLM 容器均为 `OOMKilled=true`、退出 137。未改名对照在 OOM 前通过了活性探针。未验证模型供应商调用。
- 交接：改名范围沿用 520 文件的待提交变更。既有迁移版本和 API 契约沿用原版本。证据目录为 `/tmp/zhideck-b1-closeout`。仅在隔离环境执行测试，本地提交，不推送。

## 完成记录

- 改动涉及 373 个包内文件移动，以及测试、脚本、Ruff、Alembic env、Docker、Compose、Helm 的 Python 入口和当前操作文档。基线无 `pyproject.toml`。既有迁移、数据库 schema 和 API 契约沿用原版本。
- `ruff 0.14.0 check .` 通过。前端 `npx --no-install tsc -b`、`npm run lint`、`npm run build`、`npm run i18n:check` 通过。lint 有 10 条 warning，构建有分块大小 warning。开发与生产 Compose 配置校验均通过。
- 在临时 PostgreSQL 17 上运行仓库 CI 口径。Alembic 升级、schema 检查、降到 base、重新升级均通过。`python -m unittest discover -s tests -v` 中止前通过 111 项，全量结果待验证。
- `scripts/check_gateway_e2e.py` 在隔离环境运行。真实的临时 LiteLLM 进程曾通过存活探测，API 随后的首次集成检查返回 `ConnectError`，容器已退出。端到端 0 项通过，未验证模型供应商。
- 工作区基线为 `origin/main` 的 `edddfee`。临时 PostgreSQL 数据目录使用 tmpfs，常驻服务、现役数据库与 Docker volume 未动。未 push，未合并。

## 问题

隔离 LiteLLM 容器在网关检查期间退出，退出原因未确认。本轮按执行单的失败即停要求结束。

## 收尾验证记录（177）

- 初次退出时，Docker Desktop 在撤销隔离 LiteLLM 端口转发前记录了 OOM 事件。原容器已移除，其进程日志和退出码无法取回。
- 改名分支与独立工作树中的未改名 `origin/main`（`41bb4fd`）使用同一 LiteLLM 固定镜像和隔离配置运行 `scripts/check_gateway_e2e.py`。两边首项均为 `ConnectError`，通过 0 项，脚本退出码均为 1。容器日志记录到启动阶段，Docker 状态均为 `OOMKilled=true`、退出码 137，内核日志确认虚拟机全局 OOM，剩余 swap 分别为 240 KiB 和 244 KiB。按收尾要求标为「未验（环境）」，交 169 验收判定。模型供应商调用尚未验证。
- 三轮顺序全量均执行 2,375 项，各通过 2,374 项，唯一失败是年度概览 365 天查询的 P95，分别为 1,283.2、858.2 和 1,071.4 ms（阈值 500 ms）。末轮使用宿主机临时 PostgreSQL 17.12。原用例在单独进程和新库中原样运行通过，年度概览与报表 P95 分别为 66.4 和 89.6 ms。采用同一 unittest 发现清单，对其余 2,374 项使用另一临时库复验。
