# T-188 任务中心与跨端派活接收（PLAN WB-03）

**版本**：MVP　**状态**：待开发

由派单 032 注册，038c 第 2 轮按[新版 PLAN](./PLAN-beework-workbench-portal-console.md)同步。PRD 口径以 PLAN 第一节为准。

## 依赖与外部条件

- 本仓前置：T-186、T-188/SV-01。
- 外部条件：—。

## 目标、范围与验收

**WB-03 任务中心与跨端派活接收**（MVP）：任务列表/详情/状态机、WebSocket 任务通道、门户远程派活的接收与执行回传、离线排队基础版（边界见 3.4）。依赖：WB-01、SV-01。**不再依赖 WP-05**；两端按 SV-01 协议并行开发，另由 JA-01 联合验收。
- AC-WB03-1 设备经 WebSocket 接收任务，状态按 3.2 状态机流转并回传。
- AC-WB03-2 同一 (task_id, attempt) 重复下发，设备执行与结果补传按 3.2；崩溃窗口按 JA-03 联验。
- AC-WB03-3 同一员工两台设备 D1/D2，任务指定 D2 → 只有 D2 收到。
- AC-WB03-4 无令牌或旧令牌建立通道 → 拒绝。

适用 PLAN 第四节的分组说明、第八节页面映射及第九节验收总则。涉及写操作，逐接口记录成功、校验失败、无权与跨租户用例及留证。产品待确认问题按第十一节及 合作应用 PLAN 第九节关闭。

## 子交付物登记

依赖点名子编号时，以该子项完成为准。联合验收和发布项各自签收。

| 编号 | 交付物 | 期次 | 本仓前置 | 外部条件 | 状态 |
|---|---|---|---|---|---|
| T-188/SV-01 | 服务端跨端任务协议 | MVP | — | — | 已完成 |
| T-188/JA-01 | 派活、确认、结果与审计联验 | MVP | T-188、T-190、T-199、T-201、T-188/SV-01、T-187/SV-02 | — | 待开发 |
| T-188/JA-03 | 设备重连与去重联验 | MVP | T-188、T-188/SV-01、T-189/WB-04-A、T-201 | — | 待开发 |

### SV-01 跨端任务协议

交付 PLAN §3.2、§3.4 的服务端任务提交、目标选择、状态机、下发、结果接收和服务端排队。以协议夹具独立验收门户提交、选定设备、重复提交、结果重复回传（同 seq 与新 seq）、ACK 丢失、冲突终态、无权和跨租户；对照服务端状态、响应和事务审计。设备恢复由 WB-03 与 WB-04-A 交付，JA-03 独立签收。

### JA-01 派活、确认、结果与审计联验

- **JA-01 门户派活 → 设备待确认 → 门户批准 → 设备执行 → 结果回显 → 审计合并**（MVP）：依赖 WB-03、WB-05、WP-03、WP-05、SV-01、SV-02。用例：员工 U 名下有 D1、D2；在门户选 D2，派出一个确认级别 L2 的任务（删除工作目录内样例文件）；D2 出现待确认；门户批准；D2 执行；门户看到结果。预期：同一 task_id 的审计事件序列为 提交（门户）→ 下发（D2）→ 待确认 → 批准（门户）→ 执行（D2）→ 结果；D1 无任何事件。另跑「门户拒绝」路径：设备不执行，状态已拒绝。

### JA-03 设备重连与去重联验

- **JA-03 设备重连恢复**（MVP）：依赖 SV-01、WB-03、WB-04-A、WP-05。对同一任务分别注入四种故障：① 动作前断线且有证据未启动，重连后首次执行；② 动作已生效、结果尚未落盘即杀进程，重投后从可归因回执补结果；③ 服务端已持久化结果但 ACK 丢失，即使重复发送或更换 seq，仍只有一个终态和一次执行审计；④ 动作是否已生效无法确定，进入待核对，无第二次执行。用独立的副作用计数、设备执行记录与服务端审计核对，前 3 例副作用各一次，第 4 例计数重连前后不变。

## 不在范围

范围以 PLAN 对应期次和第一节 PRD 口径为界。TA-FE / TA-BE 由 合作应用 仓交付。

## 完成情况

> 以下内容只追加、不得覆盖或删除以往轮次。阶段结束时由执行该阶段的 Agent 按第 1、2、3……轮追加记录，并同步更新看板状态。

（尚无记录，状态：待开发。）

### 第 1 轮

- 阶段：038c 第 2 轮返修，任务规格同步
- 执行者：Codex（GPT-6）
- 日期：2026-12-04
- 结论：规格与看板已按新版 PLAN 同步，待文档复验；业务任务状态保持待开发。
- 记录：更新本页范围、依赖、分期和验收要求。仅文档，无迁移或接口实现，无真实第三方引擎实跑。

### 第 2 轮（T-188/SV-01）

- 阶段：开发（子交付物 T-188/SV-01 服务端跨端任务协议）
- 执行者：开发 Agent（本地 CLI 驱动）
- 日期：2026-12-04
- 结论：开发完成，定向测试与 ruff 通过；状态由待开发改为待验收。JA-01 / JA-03 联验、真实设备端、SV-02 确认凭据均未做，见下方未完成项。
- 记录：
  - 分支 `task/T-188-sv01`，基线 main `755dfa8`（代码基线 `34b4fe1`）。迁移 `0100_device_tasks`（上游 `0099_mcp_stdio`），可升降级，`alembic check` 无差异。新表：`workbench_devices`、`device_tasks`、`device_task_events`，均带租户列与租户内复合唯一键。
  - 新增文件：`device_task_service.py`、`api/device_tasks.py`（门户侧）、`api/device_channel.py`（设备侧 HTTP 与 WebSocket）、`models/device_tasks.py`、`schemas/device_tasks.py`、迁移、`tests/test_device_tasks.py`、`tests/test_device_tasks_postgres.py`。修改：`models/__init__.py`、`api/__init__.py`、`worker/runner.py`、`worker/scheduler.py`（新增定时作业 `device_tasks.expire`）、`tests/test_worker.py`（作业数 25 改 26，并补作业名）。
  - 门户侧接口 `/api/v1/device-tasks`：`GET /state-machine`、`GET /devices`、`GET ''`（分页、过滤、仅本人）、`POST ''`（需 CSRF，幂等键，指定唯一目标设备）、`GET /{id}`、`POST /{id}/cancel`（仅下发前可取消）。设备侧 `/api/v1/device`：`POST /heartbeat`、`GET /tasks/pending`、`POST /tasks/{id}/events`、`WS /channel`。协议版本 1，状态机版本 1，共 11 个状态，终态不可再迁移。
  - 结果协议：事件按 (任务, 尝试, seq) 去重；同结果换 seq 只记一次；冲突终态只保留一个；未下发任务的结果被拒；尝试号不符被拒；设备确认后才回 ACK（事务提交后）；重连重投不开新尝试；已撤销设备的未完成任务被关闭，不重跑。
  - 审计：每次状态变化与状态机事务同提交，动作含 `device_task.submitted / queued / dispatched / started / confirmation_required / result_recorded / needs_review / rejected / cancelled / expired / device_registered / device_revoked / device_token_rotated`，另有被拒请求的审计（如 `submit_rejected`、`event_rejected`）。
  - 权限与隔离：门户接口走 `get_tenant_membership`，写操作加 `require_csrf`；只能看和操作自己的任务与设备；跨租户与他人任务返回 404；设备令牌失效、撤销或成员失效返回 401（`device.unauthorized`）。
  - 验证：`ruff 0.14.0 check .` 通过；`test_device_tasks` 21 项 + `test_worker` 18 项共 39 项通过（SQLite）；`test_device_tasks_postgres` 4 项通过（PostgreSQL：并行同键提交只建一个任务、并行提交序号不重复、同结果不同 seq 只接受一次、冲突终态只留一个）；迁移升降级与 `alembic check` 在 PostgreSQL 上通过。按指示未跑后端全量与前端检查。
  - 开发中发现并修复的缺陷：`channel_valid` 原先用 `Session.get`，会话提交后命中身份映射里的旧设备对象，通道永远看不到撤销或令牌轮换；已改为每次直接查列。对应用例 `test_the_channel_pushes_new_tasks_and_closes_when_the_device_is_revoked` 现在通过。
  - 已知限制：从 `beework.schemas` 或 `beework.errors` 开头导入会触发主线本就存在的循环导入，`device_task_service` 因此从 `beework.api.conventions` 取 `ApiError`，`test_device_tasks.py` 先导入 `beework.api`。
  - 未完成 / 存疑：① 未连真实设备端或 Tauri 客户端，无真实第三方引擎；协议只用夹具验证。② JA-01 门户派活联验、JA-03 设备重连联验未做，也依赖 SV-02 与 WB-04-A。③ 设备证书与许可（T-203/BC-01-A mTLS）未做，当前设备通道令牌是最小替身。④ 生效策略与执行前检查（BC-01-B / WB-04）、确认凭据本身（SV-02）不在本轮。⑤ 队列有效期 72 小时是 PLAN P-04 的建议值，待产品确认。⑥ `needs_review` 只到自动化终点，人工结论为后续交付。⑦ 看板 `docs/tasks/README.md` 在本分支没有 T-188 行（那些行只在计划分支 `task/T-186-208-plan-register`），本轮未改看板，计划分支合入后需把 T-188/SV-01 行同步为待验收。⑧ 本文件原样取自计划分支，该分支合入后两边会在本文件有冲突，保留双方内容即可。

### 第 3 轮（T-188/SV-01 返修，对应 052 验收 F01、F05、F06）

- 阶段：返修
- 执行者：开发 Agent（本地 CLI 驱动）
- 日期：2026-12-05
- 结论：F01、F05（SV-01 部分）已修复；F06 在本分支无需改号。定向测试与 Ruff 通过，状态改为待复验。
- 记录：
  - **F01（高）已修复**。`device_task_service.py` 新增 `_current_grant` 与 `require_active_owner`：每次读库核对设备仍为 active，且设备主人在该租户的成员状态仍为 active，不使用握手时加载的旧设备对象。`deliver_pending` 与 `record_event` 入口先调用它，失败返回 401 `device.unauthorized`，不下发、不记事件、不写审计。`channel_valid` 复用同一查询，推送轮询因此也会在成员停用后断开。`api/device_channel.py` 中 WebSocket 每收到一帧都先核对授权，失败即以 4401 关闭，不再回错误帧；`pusher` 与 `handle` 遇到 401 同样关闭。新增 3 条回归用例（在 `tests/test_device_tasks.py`）：已连接通道在成员停用后发 `started` 被断开，任务状态、事件表和审计均不变；停用后发 `sync` 被断开，排队任务不被下发；服务层用停用前加载的设备对象调用 `deliver_pending` 与 `record_event` 均得到 401。
  - **F05（中，SV-01 部分）已修复**。`tests/test_employee_role.py` 的 `EMPLOYEE_PREFIXES` 登记 `/api/v1/device-tasks`（员工自己的任务中心，路由内部仍按成员和本人过滤）。新增 `test_the_task_center_is_open_to_an_employee_and_scoped_to_them`：员工可读状态机、设备列表和任务列表，向不存在的设备提交得 404 `device_task.device_not_found`，读不存在的任务得 404。另外，`test_every_console_endpoint_refuses_an_employee` 遍历到新增的 `/device/channel` WebSocket 路由时，该路由没有 `dependant`，会让扫描器抛 `AttributeError`。现在扫描器跳过没有 `dependant` 的路由；该路由用设备令牌认证，不属于控制台端点。`/workbench/version-check` 属于 BC-01-E-MVP，在其分支处理。
  - **F06（高）本分支无需改号**。SV-01 在三条分支的合入顺序里排第一，保留 `0100_device_tasks`，上游为 `0099_mcp_stdio`。PostgreSQL 上 `alembic upgrade head` 后 `alembic heads` 为单头 `0100_device_tasks`，`alembic check` 无差异。合入后的整条链是否线性，要等 SV-02 和 BC-01-E 按顺序改号后再核对。
  - **验证**：`ruff 0.14.0 check .` 通过，`git diff --check` 通过。`test_device_tasks`、`test_device_tasks_postgres`、`test_employee_role`、`test_worker` 四个模块合计 59 项通过、0 失败，其中包含 PostgreSQL 专用测试。运行环境是一次性容器，连接 `bw-sv01-pg` 里新建的临时库 `beework_sv01_fix`，未碰主栈容器。
  - **遗留**：第一次运行曾报告 2 个错误，其一是上述扫描器的 `AttributeError`，已修。另一个只看到 `CancelledError` 的尾部，没有定位到具体用例；修复扫描器后连续两次重跑均未再出现，原因未确认，复验时请留意。未连真实设备端，F01 回归只用夹具验证。

### 第 4 轮（T-188/SV-01 合入 main）

- 阶段：合入 main
- 执行者：Codex（GPT-6）
- 日期：2026-12-05
- 结论：验收结论见 055 / 059 复验，已合入 main，看板同步为已完成。
- 记录：
  - 交付提交 `e6daeed`。`/api/v1/device-tasks` 门户端任务接口、`/api/v1/device` 设备端 HTTP 与 WebSocket 任务通道，迁移 `0100_device_tasks` 接在 `0099_mcp_stdio` 之后。合入时在 `backend/tests/test_security_hardening.py` 登记设备事件路由已有的设备令牌鉴权依赖，保持对该路由依赖的强制检查。
  - 验证：PostgreSQL 迁移升级、`alembic check`、降级至 base、重新升级及后端全量 2198 项通过。Ruff 0.14.0、前端 TypeScript / Lint / 构建、LiteLLM 网关端到端访问检查通过；前端 Lint 有 12 条警告。网关使用隔离环境和真实本地 LiteLLM，未调用模型供应商。
  - 遗留：WB-03 客户端、真实设备联调及 JA-01 / JA-03 联验待后续交付。
