# T-112 修复 memory.extract 的 JSON 响应处理

基线为任务 110 的诊断报告 `110-memory-extract-diagnose.result`。相关模块是 [T-056 长期记忆](./T-056-oc-memory.md)，需求见原 PRD 3.6.4 与演进 PRD 9.3。

## 范围与验收

1. 抽取请求经 LiteLLM 发送 JSON mode，单独使用低温和输出预算。提示词限制条目数与摘要长度。用请求级测试确认同一模型的记忆比对调用仍使用常规参数，用真实主模型和备用模型验证 LiteLLM 的参数处理。
2. 从字符串或文本块提取输出，依次尝试完整对象、围栏内对象、带说明文字的唯一完整对象。区分多个对象、截断及显式拒绝。Pydantic 校验通过后才写入。格式或结构校验失败时，用原对话纠错一次。截断时要求更短的回复。纠错仍失败则由现有队列处理。
3. 失败日志只记录会话 ID、Run ID、请求与响应模型、内容类型与长度、结束原因、输出 token 数和失败类别。任务错误仅包含安全的失败分类。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex（GPT-6）
- 日期：2026-12-07
- 结论：实现与本地回归通过。看板标为「阻塞」，等待 Docker 环境完成集成验证。
- 记录：实现提交 `2987cd2`。抽取通过单次请求的 `extra_body` 发送 JSON mode，保留 LiteLLM 现有的请求元数据、备用模型和 `drop_params` 配置。抽取使用非流式响应读取结束原因和用量，温度 0，输出预算 1536 token。提示词初次要求 UserMemory、Profile 各最多 4 条、每条 80 字，摘要 160 字。截断纠错改为各最多 2 条、每条 50 字，摘要 80 字。

## 完成记录

- 改动文件：`backend/src/beework/memory.py`、`backend/tests/test_memory.py`。未新增迁移或接口。
- 验证：锁定依赖环境下以 `PYTHONPATH=src python -m unittest discover -s tests -p <文件名> -v` 运行 `test_memory.py` 40 项、`test_worker.py` 18 项、`test_runtime.py` 28 项，全部通过。先导入 `beework.main` 后运行 `test_portal_profile.py`，14 项通过。该套件单独发现时存在应用导入环。`ruff 0.14.0 check backend` 和 `git diff --check` 通过。
- 未验（沙箱限制）：`docker compose up -d`、`./scripts/test-postgres.sh`（迁移升降级和 PostgreSQL 全量）、Compose 前端类型检查、Lint 与构建。
- 未验（沙箱限制）：`check_gateway_e2e.py`、`check_runtime_e2e.py`、真实主模型和备用模型的 JSON mode 参数处理、真实 Worker 自动结束会话入队及记忆读回。Docker socket 拒绝访问，提权请求失败。本轮只用 HTTP 模拟传输验证请求契约。

### 任务 124 返修验收口径

本轮按 121 验收的 F-01 修复。拼接后的文本必须整体解析为单个顶层 JSON 对象。说明文字、Markdown 围栏及拼接的多个对象均进入既有纠错流程。合法的嵌套条目、文本块拼接与截断重问仍有回归覆盖。

## 完成情况（续）

### 第 2 轮

- 阶段：返修（任务 124）
- 执行者：Codex（GPT-6）
- 日期：2026-12-07
- 结论：F-01 已修复，待复验。
- 记录：
  - F-01（高）已修复，提交 `236dfb9`。在 `backend/src/beework/memory.py` 移除对象扫描，在 `backend/tests/test_memory.py` 补充抽取、纠错与写入回归。
  - F-02（低）核对后保留为健壮性观察。合成探针的 5 条记忆、每条 81 字、摘要 161 字通过 Pydantic 校验。条数和长度预算由提示词约束，增加 Pydantic 数值上限超出本轮范围。

### 第 2 轮完成记录

- 探针前后对比：`{wrapper: {"session_summary":"Synthetic summary"}}` 在 121 快照用一次请求写入 `Synthetic summary`。返修后首次响应归类为 `invalid_json`，携带原对话纠错一次，只写入纠正后的摘要与画像。合法嵌套对象一次请求通过并写入。
- 本地验证：在锁定依赖环境运行 `PYTHONPATH=src python -m unittest discover -s tests -p <文件名> -v`，`test_memory.py` 41 项、`test_worker.py` 18 项、`test_runtime.py` 28 项，共 87 项通过。Ruff 0.14.0 与 `git diff --check` 通过。
- 变更范围：解析与回归测试，无迁移或 API 变更。
- 集成验证：用独立 Compose 项目启动 API、Worker、PostgreSQL 和 LiteLLM 等服务。Compose 前端类型检查、Lint 和构建通过。网关 E2E 在隔离环境启用双人复核并用占位端点后通过。使用占位端点是因为容器 DNS 把默认供应商域名解析到保留地址。
- PostgreSQL 验证：`./scripts/test-postgres.sh` 的迁移升级、`alembic check`、降级、再次升级均通过。全量运行通过前 1,730 项后被 Docker OOM 终止（退出码 137）。保留同一迁移后的测试库，从第 1,731 项起用新进程按原发现顺序补跑，余下 625 项通过，合计覆盖 2,355 项。
- Worker 冒烟：用支持长期记忆的测试租户，交由 Worker 执行空闲会话结束任务。会话结束后自动入队，`memory.extract` 成功，经本地 LiteLLM 的 `mock_response` 写入并读回 UserMemory、UserProfile 和 Session，手机号已脱敏。
- 运行时 E2E 实跑未通过。仓库脚本要求未挂载知识库的会话返回 `stub`，当前返回 `none`。本地副本调整该断言后，又发现脚本要求使用 `[手机号]` 占位符，当前存储使用部分掩码。两处脚本预期均留待另行处理。
- 未验（沙箱限制）：真实供应商主模型的 JSON mode。
- 未验（沙箱限制）：真实供应商备用模型的 JSON mode。隔离环境无真实供应商凭证，未调用供应商。

## 完成情况（续）

### 第 3 轮

- 阶段：返修（任务 142b，M-01）
- 执行者：Codex（GPT-6）
- 日期：2026-12-08
- 结论：M-01 已修复，指定回归全部通过。看板标为「阻塞」，等待完整环境检查。
- 记录：任务 124 改为解析整个响应，导致合规的 Markdown 围栏与前后带说明的 JSON 响应触发一次多余的纠错。恢复两种格式的直接解析。说明文字分支只从首个容器边界解析一次，响应中额外的容器分隔符会使校验失败，保留 F-01 对畸形外层的拦截。

### 第 3 轮完成记录

- 改动文件：`backend/src/beework/memory.py`、`backend/tests/test_memory.py`。无迁移或 API 变更。
- 新增两条写入回归在修复前均因 `invalid_json` 失败，修复后均以一次模型请求写入。拒绝用例覆盖多个对象、数组、畸形外层及非标准常量。
- 验证：以锁定依赖环境运行 `PYTHONPATH=src python -m unittest discover -s tests -p <文件名>`，`test_memory.py` 43 项、`test_worker.py` 18 项、`test_runtime.py` 28 项，共 89 项通过。Ruff 0.14.0 与 `git diff --check` 通过。
- Compose 前端类型检查、Lint 与构建在顺序重试中通过。PostgreSQL 升级、`alembic check`、降级和再次升级通过。
- 未验（沙箱限制）：`./scripts/test-postgres.sh` 的后端全量测试在 Docker 中被终止（退出码 137）。
- 未验（沙箱限制）：`check_gateway_e2e.py`。首次调用未连通，隔离 LiteLLM 容器因内存压力退出，顺序重试也未达到健康状态。
- 未验（沙箱限制）：真实主模型的 JSON mode，隔离环境没有真实供应商凭证。
- 未验（沙箱限制）：真实备用模型的 JSON mode，隔离环境没有真实供应商凭证。
- 补跑 `test_postgres_integration.py` 共 29 项，28 项通过。仪表盘 365 天查询的 P95 性能测试超阈值，修复分支单独重跑仍失败，`main`（`f4c7f9c`）在同一隔离环境也失败。该性能问题交由独立任务处理。

### 第 4 轮

- 阶段：Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-08
- 结论：通过。看板维持「阻塞」，等待完整环境检查。
- Findings：无。复核首个容器边界、额外容器分隔符拒绝及解析后 Pydantic 校验。隔离 Valkey 环境合跑三个指定套件，89 项通过。

### 第 5 轮

- 阶段：返修（147c 复验残留 finding 中-01）
- 执行者：Codex（GPT-6）
- 日期：2026-12-10
- 结论：中-01 的两个定向用例及 89 项指定回归通过，待复验。
- 记录：中-01 已修复。在 `backend/src/beework/memory.py` 扫描说明文字时跳过可识别为普通文本的成对方括号和花括号，仍拒绝额外 JSON 容器及畸形外层。在 `backend/tests/test_memory.py` 补充定向覆盖。

### 第 5 轮完成记录

- 定向验证：`Options [A/B]: {"session_summary":"ok"}.` 与 `Result: {"session_summary":"ok"}. 例如：{示例}.` 均在一次模型请求后写入摘要 `ok`。带括号说明的多对象及畸形外层仍被拒绝。
- 142b 指定回归：在锁定依赖及隔离 Valkey 环境，以 `PYTHONPATH=src:tests VALKEY_URL=redis://127.0.0.1:46379/0 python -m unittest -v test_memory test_worker test_runtime` 验证，记忆 43 项、Worker 18 项、运行时 28 项，共 89 项通过。Ruff 0.14.0 与 `git diff --check` 通过。
- 本轮使用合成模型响应，未连接真实第三方模型。全量 PostgreSQL、Compose 前端检查及网关 E2E 沿用既有验证记录。无迁移或接口改动。

### 第 6 轮

- 阶段：返修（147d 复验残留 finding 中-01）
- 执行者：Codex（GPT-6）
- 日期：2026-12-10
- 结论：中-01 残留子情形已修复，待复验。
- 记录：`backend/src/beework/memory.py` 优先整段解码，允许开头的平衡方括号说明及其嵌套方括号进入唯一对象扫描。`backend/tests/test_memory.py` 覆盖首次写入和数组、多对象、畸形外层的纠错。`[2026]` 继续按数组处理。

### 第 6 轮完成记录

- 147d 的 `[2026年 记忆总结]` 与 156 的 `Options [A/B]`、`Result: … 例如：{示例}.` 三条历史反例均在一次请求后写入摘要 `ok`。额外的开头方括号标签与嵌套方括号标签也在一次请求后写入。拒绝用例确认会请求纠错一次并在纠错失败后保持无写入。
- 隔离 Valkey 环境中用 `PYTHONPATH=src:tests VALKEY_URL=<隔离 Valkey URL> python -m unittest -v test_memory test_worker test_runtime` 运行 142b 指定回归，记忆 43 项、Worker 18 项、运行时 28 项，共 89 项通过。Ruff 0.14.0 与 `git diff --check` 通过。
- 本轮使用合成模型响应。真实 LiteLLM 主备模型、网关 E2E、PostgreSQL 全量与 Compose 前端检查未重跑。无迁移或接口改动。

### 第 7 轮

- 阶段：复验（178 重跑，M-01 第四次复验）
- 执行者：GitHub Copilot CLI（mai-code-2-flash）
- 日期：2026-12-10
- 结论：通过。高危 0，中-01 已修复并关闭。看板标为「已完成」。
- 记录：复验提交 `bfb1d83`。以下三条历史反例均在一次模型请求后写入摘要，且从数据库读回 `ok`。第二条使用中文句号原文补验。
  1. `Options [A/B]: {"session_summary":"ok"}.`
  2. `Result: {"session_summary":"ok"}. 例如：{示例}。`
  3. `[2026年 记忆总结]: {"session_summary":"ok"}.`
- Findings：高 0、中 0、低 0。开头及嵌套方括号标签、普通花括号说明通过。同类拒绝用例中的数组外层、多对象、畸形外层及多余分隔符触发一次纠错，纠错失败时无写入。未发现新问题。
- 回归：在隔离 Valkey 网络内以只读挂载运行 `PYTHONPATH=src:tests python -m unittest -v test_memory test_worker test_runtime`，记忆 43 项、Worker 18 项、运行时 28 项，共 89 项通过。
- 未验：Copilot 将真实 LiteLLM 主备模型、网关 E2E、PostgreSQL 全量迁移测试及 Compose 前端检查标为「未验（沙箱限制）」。本轮使用合成模型响应。共消耗 1.364917 AI Credits。

### 第 8 轮

- 阶段：合并验证
- 执行者：Codex（GPT-6）
- 日期：2026-12-11
- 结论：通过。保留第四次复验结论，看板维持「已完成」。
- 记录：以含包改名的 `origin/main` 为基线合并 `task/fix-memory-m01`，包含 `bfb1d83`。Git 自动将解析修复合入 `backend/src/zhideck/memory.py`。本轮同时合入 `backend/tests/test_memory.py` 的回归及任务文档，无新增迁移或接口。
- 验证：隔离 Compose 下以 `python -m unittest -v test_memory test_worker test_runtime` 跑完 89/89 项指定回归。`./scripts/test-postgres.sh` 的升级、一致性检查、降级、再次升级及后端全量 2,381/2,381 通过，0 失败、0 错误、0 跳过。Ruff 0.14.0、前端类型检查、Lint 和构建通过。
- 网关：`check_gateway_e2e.py` 使用本地 LiteLLM 验证同步、租户密钥及访问控制。使用占位供应商端点，未验证真实主备模型的 JSON mode。
