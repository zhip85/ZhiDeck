# T-210 后端测试补强

- 目标：补强 ZhiDeck 后端全量覆盖率最低的三个 Python 模块。
- 范围：以 main 为基线，在 PostgreSQL 全量测试下统计 `backend/src/zhideck` 中有可执行语句的 Python 文件，按未四舍五入的行覆盖率升序排名。覆盖率相同则优先补未覆盖行数较多的文件，再按路径排序。
- 验收：全量检查通过，在 `.result` 记录模块、新增用例数和全量总数。
- 不在范围：业务逻辑、API 和数据迁移变更。

## 完成记录

- 改动文件：`backend/tests/test_worker_entrypoint.py`、`backend/tests/test_model_testing.py`、`backend/tests/test_runtime_tracing.py` 及任务记录。
- 迁移与接口：无变更。
- 覆盖率验证：在隔离 Compose 项目中，两次运行 `./scripts/test-postgres.sh`。脚本中的测试入口通过 `coverage run --source=zhideck -m unittest discover -s tests -v` 执行，保持默认密码哈希参数及 PostgreSQL、Valkey 服务。用 `coverage json` 导出报告。
- 本次首次建立覆盖率排名，范围为 343 个有可执行语句的 ZhiDeck Python 模块。基线 2,413 项通过，三个末位模块依次为 Worker 包入口、模型连通性检查、运行时追踪。
- 单独运行 9 个新增用例全部通过。三个目标模块的专项行覆盖率均为 100%。
- 网关联验：本地真实 LiteLLM，启用测试栈的 `TENANT_LIFECYCLE_REVIEW=true`，用脚本支持的公网占位端点验证授权，未联系模型供应商。Langfuse 测试在 SDK 边界使用替身，未连接真实服务。
- 既有问题：在空进程中直接导入 `zhideck.model_testing` 会触发 `schemas` 与 `api` 的导入环。模型测试沿用应用的 API 导入路径。
- 全量结果：基线 2,413 项，补测后 2,422 项，均为 0 失败、0 跳过。三个模块的行覆盖率分别从 0%、20%、48.84% 提升到 100%，后端整体从 94.27% 提升到 94.47%。各模块新增用例数及验证范围见 [`.result`](../../.result)。
- 完成检查：隔离 `docker compose up -d --wait`、Ruff 0.14.0、`./scripts/test-postgres.sh`（升级、schema 检查、降级、再升级和全量用例）、前端 `tsc -b && npm run lint && npm run build`、`check_gateway_e2e.py` 均通过。前端保留 10 条既有 Lint 警告。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex（GPT-6）
- 日期：2026-12-13
- 结论：完成，待验收
- 记录：以 main 的 `c42b232` 为基线确认最低三模块，新增 9 个用例。补测后 PostgreSQL 全量 2,422 项通过，三个模块的行覆盖率均达 100%。

### 第 2 轮

- 阶段：Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-13
- 结论：通过
- 记录：核对两份全量覆盖率报告及用例计数，审查变更范围和测试隔离，下一状态为待验收。
- Findings：无。

### 第 3 轮

- 阶段：二轮补测开发（接派单 174）
- 执行者：Codex（GPT-6）
- 日期：2026-12-13
- 结论：完成，待验收
- 记录：以 main `c956010` 接上 `c2f1cb5` 后的 `702d19e` 为基线，补强平台集成状态、LiteLLM 客户端、门户附件与意图路由。新增 23 项，全量 2,445 项全部通过，后端整体行覆盖率从 94.46% 提升至 94.70%。

### 第 4 轮

- 阶段：Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-13
- 结论：通过
- 记录：核对基线与最终全量报告、用例增量和四个模块的覆盖率。检查外部 HTTP 替身、数据库夹具和依赖覆盖的隔离。下一状态为待验收。
- Findings：无。

## 二轮完成记录

- 选择范围：覆盖基线排名最低的三个模块，并补测与集成状态同一验证链路的 LiteLLM 客户端（基线第 5）。
- 改动文件：`backend/tests/test_platform_integrations.py`、`backend/tests/test_portal_attachment_content.py`、`backend/tests/test_intent_service.py`、`backend/tests/test_integrations.py`、任务看板、开发状态、[覆盖率结果](../../.result)及本记录。
- 迁移与接口：无变更。
- 验证命令与结果：`docker compose up -d --wait`、Ruff 0.14.0 `check .`、`./scripts/test-postgres.sh` 的迁移和测试步骤、`npx tsc -b && npm run lint && npm run build`、`check_gateway_e2e.py` 均通过。两轮全量以 `coverage run --source=zhideck -m unittest discover -s tests -v` 执行脚本原有测试入口，各用独立 PostgreSQL 临时库。Ruff 经同版本容器执行。
- 验证环境：本地真实 LiteLLM 本轮通过网关联验，未调用模型供应商。新增用例经 HTTP 测试传输或本地数据库执行，未连接真实知识或追踪引擎。
- 验证调整：初次执行时，全量容器继承了网关联验用的租户复核开关，使验证默认行为的基线用例失败。将开关限定到网关联验后，基线与补测版均按默认开关完整复跑。
- 遗留问题：前端仍有 10 条既有 Lint 警告。
