# T-187 助理会话（PLAN WB-02）

**版本**：MVP　**状态**：待开发

由派单 032 注册，038c 第 2 轮按[新版 PLAN](./PLAN-beework-workbench-portal-console.md)同步。PRD 口径以 PLAN 第一节为准。

## 依赖与外部条件

- 本仓前置：T-187/SV-02。
- 外部条件：Runtime 会话接口。

## 目标、范围与验收

**WB-02 助理会话**（MVP）：主会话（简报卡、任务拆解、执行轨迹）、旁聊、会话服务端同步（与门户同一会话）。依赖：Runtime 会话接口、SV-02。
- AC-WB02-1 同一员工在 Workbench 发起会话 S，在门户打开同一 session_id，消息序、执行轨迹、任务状态、确认状态一致。
- AC-WB02-2 反向接续：门户发起会话，Workbench 续接；两端交替各发 3 轮，服务端消息序无缺失、无重复。
- AC-WB02-3 他人 session_id → 403；跨租户 session_id → 404。

适用 PLAN 第四节的分组说明、第八节页面映射及第九节验收总则。涉及写操作，逐接口记录成功、校验失败、无权与跨租户用例及留证。产品待确认问题按第十一节及 合作应用 PLAN 第九节关闭。

## 子交付物登记

依赖点名子编号时，以该子项完成为准。联合验收和发布项各自签收。

| 编号 | 交付物 | 期次 | 本仓前置 | 外部条件 | 状态 |
|---|---|---|---|---|---|
| T-187/SV-02 | 服务端会话、确认与审计关联 | MVP | — | Runtime 会话接口；复用 T-143 会话与 T-022、T-161 审批基础，复用项不新增开工依赖 | 已完成 |
| T-187/JA-02 | 双向接续联验 | MVP | T-187、T-187/SV-02、T-188、T-198、T-201 | — | 待开发 |

### SV-02 会话、确认与审计关联

交付 PLAN §3.2、§3.3 的会话标识与消息序、单一服务端确认状态及任务审计关联。以服务端用例独立验证双向续聊同一 session_id、确认凭证绑定任务与动作、并发决策单终态、撤权后拒绝、跨租户隔离和同一 task_id 的关联审计。

### JA-02 双向接续联验

- **JA-02 双向接续**（MVP）：同一员工在 Workbench 与门户交替对话与派活，会话序、任务状态、确认状态在两端一致（对应 AC-WB02-1/2）。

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

### 第 2 轮（T-187/SV-02）

- 阶段：开发（子交付物 T-187/SV-02 服务端会话、确认与审计关联）
- 执行者：开发 Agent（本地 CLI 驱动）
- 日期：2026-12-04
- 结论：开发完成，定向测试、回归与 ruff 通过；SV-02 状态由待开发改为待验收。T-187 本体（WB-02 客户端）与 JA-02 联验未做，业务任务状态保持待开发。
- 记录：
  - 分支 `task/T-187-sv02`，基线 main `755dfa8`（代码基线 `34b4fe1`，两者仅差一个文档提交）。迁移 `0100_cross_end_session`（上游 `0099_mcp_stdio`），可升降级。
  - 设计：session_id 即 T-143 的门户会话 id（`conversations.id`），消息仍在 `messages`，按 `seq` 定序，不另建会话表。新增三表：`cross_end_message_keys`（发送幂等）、`cross_end_confirmations`（确认状态的单一来源，批准后的记录即确认凭证）、`task_audit_links`（审计按 task_id 关联）。
  - 新增文件：`models/cross_end.py`、`schemas/cross_end.py`、`cross_end_service.py`、`api/cross_end.py`、迁移、`tests/test_cross_end.py`。修改：`models/__init__.py`、`api/__init__.py`（注册）、`api/members.py`（成员停用与移除时同事务撤销其确认）、`tests/test_employee_role.py`（员工可访问前缀登记 `/api/v1/cross-end/`）。
  - 接口 `/api/v1/cross-end`（需门户席位或租户成员，写操作带 CSRF）：`GET/POST /sessions`、`GET/POST /sessions/{id}/messages`（`after_seq` 游标、`client_message_id` 幂等；同键同内容重放原结果，同键异内容 409）；`POST/GET /confirmations`、`GET /confirmations/{id}`、`POST /confirmations/{id}/decision`、`POST /confirmations/{id}/verify`；`POST/GET /tasks/{task_id}/audit`。模型调用复用 `portal_chat.chat`，不另写运行路径。
  - 规则：他人 session_id 403 并写审计，跨租户、不存在、已删除为 404；他人或跨租户的确认与任务一律 404。同一 confirmation_id 只接受第一个终态决策（条件更新定胜负），后到者 409 `confirmation.already_decided` 并留审计。凭证绑定租户、用户、设备、task_id、attempt 和动作摘要（规范化参数加目标）及有效期，任一不符 403 并在当前任务下留审计，无副作用；确认级别 L3 请求被拒。撤权（成员停用、移除）将待确认与已批准的确认置「已撤销」，之后的批准与校验被拒并留审计。客户端审计回传按 (task, source, event_key) 幂等，同键异载荷 409 留痕；确认与凭证类事件只由服务端写入。同一 task_id 的事件合并为一条按审计链序的任务审计，仅任务归属人可读。
  - 验证（均在一次性容器 `beework-api:latest` 内，SQLite，只读挂载源码，未碰主栈容器、数据库与 compose）：`test_cross_end` 20 项通过（含 4 线程并发决策只留 1 个终态、双端交替各 3 轮消息序无缺口无重复）；回归 `test_employee_role` + `test_open_api` + `test_tenant_auth` 76 项通过；另跑成员相关五个模块（`test_employee_role`、`test_tenant_auth`、`test_tenant_profiles`、`test_tenant_admin_reset`、`test_admin_invitation_resend`）共 119 项，唯一失败是 `test_employee_role` 的员工可访问白名单（已登记并复跑通过）；其余三个模块在白名单修复后未重跑，该修复只动了测试常量。`ruff 0.14.0 check .` 通过。迁移在独立一次性 PostgreSQL 17 容器上完成升级、`alembic check`（无差异）、降到 `0099_mcp_stdio`、再升、降到 base、再升。按指示未跑后端全量与前端检查。
  - 既有失败（与本任务无关）：main 上 `test_portal_chat` 42 项中 `test_streaming_relays_start_delta_and_done` 失败（期望 delta，只收到 start、done）；计划分支提交 `2861118` 在修它，未并入 main，本轮未改。
  - 未连真实第三方引擎；运行用测试夹具的假网关模型。PostgreSQL 并发用例未单独编写，并发决策的 PostgreSQL 行为只由条件更新语义保证，SQLite 下已验证。
  - 未完成 / 存疑：① 迁移编号与 SV-01 冲突：SV-01 在 `task/T-188-sv01` 也用 `0100_device_tasks`（上游同为 `0099_mcp_stdio`），两分支合并会有两个 head，需补 merge 迁移，或后合入者改号。② 任务归属：SV-01 的 `device_tasks` 未接入。SV-02 提供 `register_task_owner_lookup`，SV-01 合入后必须注册其归属查询；注册前以首个回传者为归属人，且确认创建、审计回传不校验设备确属该用户。③ `device_id` 目前只作为绑定值，未校验设备存在、归属和未吊销，待 SV-01 合入后接入。④ SV-01 的 `/device-tasks` 同样走租户成员依赖，其分支未登记 `test_employee_role` 白名单，合并后该用例会失败，需登记。⑤ 凭证为服务端确认记录加校验接口，未做离线可本地验签的签名凭证，该部分属 BC-01-B / WB-04-A。⑥ 确认有效期默认 15 分钟，上限 24 小时，为暂定值，待产品确认。⑦ 确认过期按读取时判定，没有定时批量落库，过期审计在首次被触达时写入。⑧ 撤权钩子只挂在成员停用与移除；设备吊销（SV-01 / BC-01-A）和角色收窄后的撤销尚未接线，`revoke_confirmations` 已支持按设备撤销。⑨ 发送接口走非流式，阻塞等待回答；流式与进行中回答的断线续传沿用 T-143 的限制。⑩ 看板 `docs/tasks/README.md` 在本分支没有 T-187 行（行只在 `task/T-186-208-plan-register`），本轮未改，计划分支合入后需把 SV-02 同步为待验收。⑪ 本文件与 PLAN 原样取自计划分支，合入后两边在本文件有冲突，保留双方内容即可。

### 第 3 轮（T-187/SV-02 返修，对应 052 验收 F02、F03、F04、F06）

- 阶段：返修（052 批量验收 findings 逐条处理）
- 执行者：开发 Agent（本地 CLI 驱动）
- 日期：2026-12-05
- 结论：F02、F03、F04、F06 已修复，定向测试与 ruff 通过；SV-02 状态改为待复验。看板 `docs/tasks/README.md` 在本分支没有 T-187 行，状态同步只记在 `docs/development-status.md`。
- 记录：
  - 分支做法：本分支先 `git merge --no-ff` 并入返修后的 `task/T-188-sv01`（`e6daeed`），提交 `c7e799e`（解决 `test_employee_role` 前缀与状态文档冲突）；因此本分支现含 SV-01 的提交与代码，合入顺序必须是 SV-01 → SV-02。
  - **F06（已修复）**：迁移 `0100_cross_end_session` 改名为 `0101_cross_end_session`（`git mv`），down_revision 改为 `0100_device_tasks`。PostgreSQL 上 `alembic upgrade head` 后 `alembic heads` 为单头 `0101_cross_end_session`，`alembic check` 无差异，降到 `0100_device_tasks` 再升回成功。文档中的旧编号引用已同步。
  - **F02（已修复）**：删除 `register_task_owner_lookup` 与「无记录放行、首条审计建立归属」的逻辑。`device_tasks` 是唯一权威：任务不存在、属于他人或他租户，`ensure_task_owner` 统一 404。创建确认时核对 device、attempt、动作摘要（SV-01 的 `action_digest`）与确认级别，不符 409 `confirmation.task_mismatch` 并留审计；任务已结束 409 `confirmation.task_closed`。`verify_voucher` 额外对照真实任务记录（缺失或非本人记 `task_record`，并核对 device、attempt、action），任务已结束 409 `confirmation.task_closed`。另一租户向同一 task_id 写审计现在得 404，且不产生任何关联行。
  - **F03（已修复）**：`device_task_service._audit` 在事件带 task_id 且任务在本租户存在时，同事务写入 `TaskAuditLink(source='server', stage=<动作名>)`；`device_mismatch` 的拒绝事件不关联。任务审计汇总现在含 SV-01 的 submitted、queued、dispatched、started、result 等真实状态事件。`AuditIngest.stage` 收窄为只允许 `task_executed`，客户端不能再补报或伪造任务状态。测试改为真实 SV-01 任务加服务端事件加客户端 `task_executed` 的序列。
  - **F04（已修复）**：`portal_chat.chat` 拆出 `run_chat(..., on_user_message=)`。跨端发送在运行时同一事务内、用户消息入库时把幂等键置为 `accepted` 并写入 session_id、run_id、user_seq（新会话同事务写 `cross_end.session_started` 审计）。进程在等待回答时中断，键不会停在 pending 被十分钟后删除重发：重试同键先在已有助手回复时补写 reply_seq、置 done 并重放，尚无回复则 409 `cross_end.send_accepted`，不会再次运行。仅运行时未接收（键仍 pending）的失败才释放键。移除了 `POST_START_ERRORS`。
  - 改动文件：`backend/migrations/versions/0101_cross_end_session.py`（由 0100 改名）、`backend/src/beework/cross_end_service.py`、`api/cross_end.py`、`api/portal_chat.py`、`device_task_service.py`、`schemas/cross_end.py`、`tests/test_cross_end.py`、`docs/development-status.md`、本文件。
  - 验证（一次性 PostgreSQL 17 容器 + Python 3.12 镜像，临时库，未碰主栈容器）：`ruff 0.14.0 check .` 通过；`test_cross_end` 24 项通过（新增 F02 三条、F04 一条回归，其余改用真实 SV-01 任务）；`test_employee_role` 13、`test_device_tasks` 24、`test_device_tasks_postgres` 4、`test_worker` 18 项通过；`test_portal_chat` 42 项中 1 项失败，为 `test_streaming_relays_start_delta_and_done`，与返修前 main 上既有失败相同（修复在计划分支 `2861118`），本轮未改。
  - 未连真实第三方引擎。遗留：设备吊销撤权钩子仍未接线；离线可验签凭证属 BC-01-B / WB-04-A；JA-02 联验未做；`test_cross_end` 的 F04 用例用 mock 模拟等待回答时进程中断，未做真实进程杀死。

### 第 4 轮（T-187/SV-02 返修第二轮，对应 055 复验 F04）

- 阶段：返修（055 复验 findings 逐条处理）
- 执行者：开发 Agent（本地 CLI 驱动）
- 日期：2026-12-05
- 结论：F04 已修复，定向测试与 ruff 通过；SV-02 状态改为待复验。看板在本分支没有 T-187 行，不改。
- 记录：
  - **F04（已修复，以 055 原文为准）**：055 指出的是过期清理与接收状态转换没有互斥：重试读到过期的 `pending` 后，原请求若先提交消息和 `accepted`，重试仍按主键无条件删除该键并再次启动运行时。修复分三处。
    1. 过期回收改为条件 DELETE，只删 `id` 匹配且 `status='pending'` 的行；已被改为 `accepted` 的行不会被删，循环重读后得到 409 `cross_end.send_accepted`。
    2. 接收转换（`accept` 钩子）改为条件 UPDATE（`WHERE id=? AND status='pending'`）并检查 rowcount。没抢到（键已被回收）则抛 409 `cross_end.send_in_progress`，此时该运行时事务尚未提交，用户消息与运行随之回滚，不会再启动。
    3. 读取键时加 `populate_existing`，避免会话里的旧状态掩盖对方已提交的结果。
  - 新增回归 2 条：`test_reclaiming_a_stale_key_never_deletes_one_the_original_send_accepted_meanwhile`（重试读到过期 pending 后、回收前原请求提交 accepted：键保留，运行时不被再次调用）；`test_a_send_whose_key_was_reclaimed_is_not_accepted_by_the_runtime`（原请求进入接收钩子时键已被回收：409，无残留键）。两条在未修复代码上均失败（1 失败、1 错误），修复后通过。
  - 改动文件：`backend/src/beework/api/cross_end.py`、`backend/tests/test_cross_end.py`、本文件。无迁移改动。
  - 验证（一次性容器 `bw-sv01-tools:latest`，Python 3.12，SQLite，只读思路挂载 worktree，未碰主栈容器）：`test_cross_end` 26 项通过；`ruff 0.14.0 check .` 通过。
  - 局限：并发由测试里在关键点插入对方提交来确定性复现，跑在 SQLite；PostgreSQL 下的行为只由条件 DELETE/UPDATE 的语句级原子性保证，本轮未做 PostgreSQL 真并发用例。延续上一轮遗留：F04 的“进程中断”用例仍用 mock，未做真实杀进程。

### 第 5 轮（T-187/SV-02 合入 main）

- 阶段：合入 main
- 执行者：Codex（GPT-6）
- 日期：2026-12-05
- 结论：验收结论见 055 / 059 复验，已合入 main，看板同步为已完成。
- 记录：
  - 交付提交 `8724228`。`/api/v1/cross-end` 会话、任务确认与审计接口，迁移 `0101_cross_end_session` 接在 `0100_device_tasks` 之后。
  - 验证：PostgreSQL 迁移升级、`alembic check`、降级至 base、重新升级及后端全量 2198 项通过。Ruff 0.14.0、前端 TypeScript / Lint / 构建、LiteLLM 网关端到端访问检查通过；前端 Lint 有 12 条警告。网关使用隔离环境和真实本地 LiteLLM，未调用模型供应商。
  - 遗留：WB-02 客户端和 JA-02 双向接续联验待后续交付。
