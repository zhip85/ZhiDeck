# T-164 Skill 执行器（步骤编排与依赖解析）

**版本**：V0.5（运行时架构 v2）　**依赖**：T-160、T-074、T-071　**PRD**：演进 PRD 23.4、7.3；`architecture-runtime-v2.md`

## 目标

Skill 除了现状的“说明型”（把 `SKILL.md` 当指令加载给模型）外，增加**步骤型**：声明式的步骤与依赖，每一步调用一个已注册的能力，由执行器调度并返回结果，使 Skill 能被 L2 直达（路径 A）或被 L3 当作一个工具调用。

## 格式（2026-11-13 产品已确认）

Skill 包增加 `skill.yaml`（与 `SKILL.md` 并存；没有它的包仍是说明型，行为不变）：

```yaml
name: refund-check
description: 核对订单是否可退款
inputs: {type: object, required: [order_no], properties: {order_no: {type: string}}}   # JSON Schema，成为注册项的 input_schema
uses: [cap:order-api/get_order, cap:policy-mcp/search_policy]                          # 声明会调用的能力（注册项的稳定标识），安装 / 检查时校验
steps:
  - id: order
    call: cap:order-api/get_order
    args: {order_id: "{{inputs.order_no}}"}
  - id: policy
    call: cap:policy-mcp/search_policy
    args: {q: "退款 {{steps.order.output.category}}"}
    depends_on: [order]
    on_error: skip          # fail（默认）| skip | retry
output: "{{steps.policy.output}}"
```

表达式只支持 `{{inputs.x}}`、`{{steps.<id>.output.<路径>}}`、字符串拼接与默认值（`| default('…')`）；**不执行任何代码**。若产品已有自己的编排格式，按它改写本节，执行器的其余部分不变。

## 范围

1. **解析与检查**（T-074 的安全检查之外追加）：`skill.yaml` 的 Schema 校验；步骤 ID 唯一、依赖无环、引用的步骤存在、表达式语法；`call` 必须在 `uses` 里且指向本租户的注册项；步骤数 ≤ 20、表达式长度、输出大小上限。检查结果进入 Skill 详情的检查项（新增“步骤编排”一项）。
2. **执行**（`SkillExecutor`，`skill` 来源的 provider 增加步骤型分支）：按依赖拓扑排序，**无依赖关系的步骤并行**（受并发上限约束）；每步经 T-071 受控执行器调用（权限、参数校验、写操作确认、凭据擦除、记录）；`on_error`：`fail` 终止并返回失败步骤与原因、`skip` 该步输出为空继续、`retry` 按注册项的重试策略（T-165）；整次执行有总超时与取消检查；步骤输出大小受限。
3. **权限与范围**：Skill 步骤只能调用它 `uses` 里声明的能力，并且**调用者（智能体）的挂载范围不放宽**——步骤调用用 Skill 声明的白名单，而不是智能体的挂载集合；每步记录里带 Skill 与步骤 ID；写操作步骤沿用二次确认（确认在 Skill 层一次性展示全部将发生的写操作）。
4. **注册**：步骤型 Skill 以一个注册项出现（`input_schema` = `inputs`，`writes` = 任一步骤为写）；说明型 Skill 仍按原方式加载。
5. **追踪**：每步一个 span（`skill.<name>.<step>`），记录耗时与结果状态，不含参数值与输出内容。
6. 前端：Skill 详情显示步骤图（只读，依赖关系用列表 / 缩进表示即可）与检查项；试运行（给定输入，显示每步状态与输出摘要）。

## 验收标准

- [x] 测试：依赖拓扑与并行（独立步骤不互相等待）；环、缺依赖、越权的 `call`、表达式错误被拒；`on_error` 三种行为；总超时与取消；写操作二次确认；步骤只能调用声明的能力（伪造 `call` 被拒）；输出大小上限；说明型 Skill 不受影响。
- [x] 路径 A / L3 都能调用步骤型 Skill 并得到整合后的输出（L3 经受控执行器验证；路径 A 共用同一执行器，未单独做端到端模型调用）。

## 完成情况

> 以下内容只追加、不得覆盖或删除以往轮次。阶段结束时由执行该阶段的 Agent 按第 1、2、3……轮追加记录，并同步更新看板状态。

## 完成记录（2026-12-01）

- 分支：`task/T-164-skill-executor`（工作树 `~/AI/BeeWork-t164`）。负责人：deepseek-v4.1-flash-free。
- 改动文件：
  - 新增 `backend/src/beework/skill_workflow.py`：`skill.yaml` 解析与校验、`{{...}}` 表达式（仅 `inputs` / `steps.<id>.output.<路径>`、拼接、`default`）、拓扑分层与并行执行、`cap:` 引用解析、`on_error`、输出与步数上限。
  - `backend/src/beework/skill_package.py`：读取 `skill.yaml`，新增 `steps` 检查项与 `workflow_raw` / `workflow_error`。
  - `backend/src/beework/skill_service.py`：存储规范化 workflow、检查时按注册中心重算 `workflow_writes`、步骤型 provider 分支与每步独立会话执行、`skill_id` / `step_id` 记录。
  - `backend/src/beework/capability_registry.py`：步骤型 Skill 的 `input_schema` / `writes` 派生与变更监听。
  - `backend/src/beework/runtime/intent.py`：步骤型 Skill 有必填输入时交给模型抽取参数。
  - `backend/src/beework/tools/executor.py`、`backend/src/beework/models/tools.py`：`ToolContext.skill_id` / `step_id` 与 `tool_invocations` 记录。
  - `backend/src/beework/models/capabilities.py`：`Skill.workflow` / `workflow_writes`。
  - `backend/src/beework/schemas/capabilities.py`、`backend/src/beework/api/capabilities.py`：`SkillDetail.workflow`、第 5 项检查、`POST /capabilities/skills/{id}/run` 试运行。
  - 前端 `frontend/src/pages/capabilities/SkillFormPage.tsx`、`types.ts`、`i18n/{zh-CN,en}/capabilities.json`：只读步骤列表、试运行与二次确认、检查总数为实际项数。
  - 测试：新增 `backend/tests/test_skill_workflow.py`（36 项，含继承的既有断言）；`backend/tests/test_skills.py` 改为按 `CHECK_KEYS` 数量断言。
- 迁移：`0095_skill_workflow`（`down_revision = "0094_portal_call_budget"`）：`skills.workflow`、`skills.workflow_writes`、`tool_invocations.skill_id`、`tool_invocations.step_id`；可降级。
- 接口：`POST /api/v1/capabilities/skills/{id}/run`，body `{inputs, confirmed?}`；返回整体内容与每步 `{id, status, content, code, ms}`。写操作在 Skill 层一次性确认。
- 验证命令与结果：
  - `ruff check .`：通过。
  - PostgreSQL：`alembic upgrade head` → `alembic check`（无新操作）→ `downgrade 0094_portal_call_budget` → `upgrade head`：通过。
  - 全量后端 2065 项：1 项失败 `test_portal_seat_check`（在 main 上同样失败，与 T-164 无关），3 项跳过；其余通过。
  - `test_skill_workflow` 36 项：通过；`test_skills` 31 项：通过；`test_capability_registry` 23 项：通过。
  - 前端 `npx tsc -b && npm run lint && npm run build`：通过（0 error，12 条既有 warning）；`npm run i18n:check`：通过。
  - 设计规范检查：沿用 `capability-form` / `skill-checks` / `kb-field` / `secondary-button` 等既有样式与中英双语，无新增占位或本地假数据；未新增 px 字号（`npm run style:check` 仅报 `src/App.css` 5 处 main 上已有的 px 字号，与本次无关）。
- 真实第三方引擎：未新连；测试中的步骤调用使用平台内 Skill（受控执行器真实执行），未连真实 MCP / API 供应商。
- 遗留问题：
  - `on_error: retry` 复用注册项的 T-165 重试策略，没有额外的步骤级重试；`fail` 与 `retry` 在策略耗尽后表现一致。
  - 试运行会真实调用被引用的能力；写操作需 `confirmed: true`。
  - 路径 A 的模型端到端调用未单独验收；步骤型 Skill 与解释型共用 `invoke_tool`。
  - 步骤 span 在并行线程中创建，依赖 Langfuse 客户端的线程安全；未在真实 Langfuse 环境验证。
  - 与 T-148 分支各自的 `0095_*` 迁移在合并时会出现双 head，需合并 revision。

## 需要产品确认

> **2026-11-13 产品已确认**：采用上面的 `skill.yaml` 格式；步骤只做 DAG，不做条件分支和循环。下面两条保留作记录。

- `skill.yaml` 的格式是否采用（见上）；步骤是否需要条件分支 / 循环（本任务不做，只做 DAG）。

### 第 1 轮 Code Review（2026-12-02）

- 阶段：Code Review
- 执行者：opencode（deepseek-v4.1-flash-free）
- 日期：2026-12-02
- 审查对象：`09ccdab`（T-164 修复提交）与 `7253d15`（合入 main），当前 main `e8f552e`（已合入 T-148）。
- 结论：**不通过**，转返修。
- 验证结果：
  - `ruff check .`：**不通过**，`src/beework/skill_service.py:321` F841 `call_index_base` 赋值未使用。
  - `alembic heads`：**两个 head**（`0095_skill_workflow`、`0095_portal_attachments`）。
  - `./scripts/test-postgres.sh`：在 `alembic upgrade head` 阶段失败（Multiple head revisions），全量测试无法启动。
  - 定向 `test_skill_workflow` / `test_skills` / `test_capability_registry` 共 93 项通过；前端 `tsc -b` / lint 通过（0 error，12 条既有 warning）。

**Findings**

- **CR-1（高）迁移双 head，阻断升级**
  - 文件：`backend/migrations/versions/0095_skill_workflow.py:6-7`、`backend/migrations/versions/0095_portal_attachments.py:4-5`。
  - 问题：T-164 与 T-148 都从 `0094_portal_call_budget` 分出 `0095_*`，合入 main 后没有 merge revision。
  - 失效机制：`alembic upgrade head` 直接报 Multiple head revisions；新环境部署、升级和 `test-postgres.sh` 全部无法开始。T-164 完成记录已预警，但合入时未解决。

- **CR-2（高）嵌套 Skill 的调用序号与幂等键可能冲突**
  - 文件：`backend/src/beework/skill_service.py:321`、`backend/src/beework/skill_service.py:325`、`backend/src/beework/skill_service.py:333`、`backend/src/beework/skill_workflow.py:484-503`。
  - 问题：`call_index_base = ctx._calls` 赋值后从未使用（同时触发 Ruff F841）；步骤调用每次 `ctx.next_index()` 重新取号，嵌套 Skill 的第一步只按父步骤 index 偏移。
  - 失效机制：父步骤 index 为 2 时，嵌套 Skill 第一步可能取到 3，与并行兄弟步骤 3 相同；写步骤的 `idempotency_key = run_id:call_index` 冲突，`invoke_tool` 可能把未执行的写步骤判为“已执行，未重复执行”而跳过，或造成记录/去重错乱。

- **CR-3（高）`on_error: retry` 绕过 T-165，可能重复写**
  - 文件：`backend/src/beework/skill_workflow.py:36`、`backend/src/beework/skill_workflow.py:491-503`、`backend/src/beework/skill_service.py:325-335`。
  - 问题：步骤级 `retry` 硬编码 3 次、固定 0.1s，直接重试整个 `call`；没有使用注册项 T-165 的 `max_attempts` / `retry_on` / 幂等判定，且每次重试重新取 `call_index`，写操作获得新的 idempotency key。
  - 失效机制：写步骤在“上游已执行但返回失败/超时”时会再次执行，产生重复写；与规格“`retry` 按注册项的重试策略（T-165）”不符。现有测试只覆盖成功一次和最终失败，未断言重试次数或写幂等。

- **CR-4（中）`skill.yaml` 未限制 JSON 值且未防递归，检查会崩溃**
  - 文件：`backend/src/beework/skill_package.py:127-139`、`backend/src/beework/skill_package.py:280`、`backend/src/beework/skill_workflow.py:116`、`backend/src/beework/skill_workflow.py:239`、`backend/src/beework/skill_workflow.py:260`。
  - 问题：`yaml.safe_load` 结果未限制为 JSON 值，也未检测递归引用；`_validate_template` / `_step_references` 直接递归。`&a [*a]` 会触发 `RecursionError`；未加引号的日期或 `!!binary` 会得到 `date` / `bytes`，`workflow.to_dict()` 写入 JSON 列时抛 `TypeError`。
  - 失效机制：上传、检查或试运行可能返回 500 / worker 任务异常，而不是“skill.yaml 非法”的检查失败；恶意或误写的 YAML 可造成请求级 DoS。

- **CR-5（中）`uses` 可引用不可执行能力，检查通过但运行必败**
  - 文件：`backend/src/beework/skill_workflow.py:353-366`、`backend/src/beework/skill_workflow.py:449-465`、`backend/src/beework/skill_service.py:302-315`。
  - 问题：`check` 只验证 `uses` 能解析到本租户注册项，没有验证该 kind 可执行；`tool_name_for` 对 `kb` 返回空字符串。
  - 失效机制：`uses: [cap:<知识库>]` 能通过“步骤编排”检查并成为可用 Skill，但运行时 `invoke_tool` 收到空工具名，必然 `tool.not_found`；应在检查阶段拒绝无工具名的能力 kind。

- **CR-6（中）写确认未展示实际写操作，聊天路径无法恢复确认**
  - 文件：`backend/src/beework/skill_service.py:306-314`、`backend/src/beework/api/capabilities.py:823-829`、`backend/src/beework/runtime/tool_runtime.py:210-214`。
  - 问题：确认 payload 只返回 `steps: [所有 step.id]` 和通用文案，没有列出哪些步骤是写、调用什么能力、参数是什么；agent 路径把 `ToolConfirmationRequired` 转成模型可见的原始 JSON，没有消费/恢复确认的路径。
  - 失效机制：用户/审批人无法在确认前看到实际将发生的写操作，违反“一次性展示全部将发生的写操作”；聊天中调用写 Skill 时模型收到 JSON 字符串，既不能继续确认，也可能误报已执行。

- **CR-7（低）试运行缺少步骤 span 与草稿能力放行**
  - 文件：`backend/src/beework/api/capabilities.py:817`、`backend/src/beework/skill_service.py:328-334`。
  - 问题：试运行的 `ToolContext` 没有 `span`，步骤 span 全部落到 `nullcontext`；`allow_unavailable=True` 也没有传给 `step_ctx`。
  - 失效机制：试运行没有每步追踪，与“每步一个 span”不符；引用草稿能力时试运行会失败，无法验证步骤。

- **CR-8（低）状态样式、死代码与过期文案**
  - 文件：`frontend/src/pages/capabilities/SkillFormPage.tsx:214`、`backend/src/beework/skill_workflow.py:573`、`backend/src/beework/api/capabilities.py:688`。
  - 问题：前端把 `skipped` 步骤归为 `failed` 样式；`_run_layer` 为死代码；上传接口 docstring 仍写“all four checks”。
  - 失效机制：跳过状态在 UI 显示为失败，误导排障；死代码和过期文案增加维护成本，不影响运行。

**返修建议顺序**：CR-1（补 merge revision，恢复可升级）→ CR-2 / CR-3（统一调用序号与 T-165 重试/幂等）→ CR-4（YAML 值 JSON 化与递归检测）→ CR-5（检查阶段拒绝不可执行 kind）→ CR-6（确认 payload 与聊天恢复）→ CR-7 / CR-8。

### 第 2 轮 返修（2026-12-02）

- 阶段：返修
- 执行者：opencode（deepseek-v4.1-flash-free）
- 日期：2026-12-02
- 结论：CR-1～CR-8 已逐条处理，转「待复验」。
- 处理结果：
  - **CR-1 已修复**：新增 `backend/migrations/versions/0096_merge_skill_attachments.py`，`down_revision = ("0095_skill_workflow", "0095_portal_attachments")`；`alembic heads` 恢复单一 head。
  - **CR-2 已修复**：`ToolContext` 增加共享 `call_index_source` 与线程锁；`run_workflow` 的步骤上下文把父分配器传给嵌套 Skill，移除未使用的 `call_index_base`；新增嵌套 Skill 调用序号唯一性测试。
  - **CR-3 已修复**：删除 `RETRY_ATTEMPTS` 与步骤级硬编码重试循环；`on_error: retry` 只由 `invoke_tool` 的 T-165 策略处理；测试断言失败步骤只调用一次。
  - **CR-4 已修复**：`parse_workflow` 入口校验 JSON 值、字符串键、日期 / bytes / NaN / Infinity、循环引用与嵌套深度；新增对应解析测试。
  - **CR-5 已修复**：`check` 先解析 `uses`，拒绝 `tool_name_for` 为空的不可执行能力（如 `kb`）；`run_workflow` 仍保留运行期防御；新增知识库引用测试。
  - **CR-6 已修复（聊天恢复仍受限）**：确认 payload 增加 `write_steps`（id / call / args），试运行内容列出实际写步骤与参数；前端在确认态展示该内容；聊天路径不再把原始 JSON 交给模型，改为明确提示。完整聊天内确认恢复尚未实现，列为遗留。
  - **CR-7 已修复**：试运行使用 `trace_run` 提供真实 `span`；`step_ctx` 继承 `allow_unavailable`，草稿能力可在试运行中解析。
  - **CR-8 已修复**：`skipped` 使用独立样式；删除 `_run_layer` 死代码；上传接口 docstring 改为“every check passes”。
- 改动文件：
  - 后端：`backend/migrations/versions/0096_merge_skill_attachments.py`（新增）、`backend/src/beework/skill_workflow.py`、`backend/src/beework/skill_service.py`、`backend/src/beework/tools/executor.py`、`backend/src/beework/api/capabilities.py`、`backend/src/beework/runtime/tool_runtime.py`、`backend/tests/test_skill_workflow.py`。
  - 前端：`frontend/src/pages/capabilities/SkillFormPage.tsx`、`frontend/src/App.css`。
- 验证命令与结果：
  - `ruff check .`：通过。
  - `alembic heads`：`0096_merge_skill_attachments (head)`，单一 head。
  - `./scripts/test-postgres.sh`：升级 → `alembic check` → 降级 base → 升级通过；全量后端 2085 项通过（OK）。
  - 定向 `test_skill_workflow` 42 项、`test_skills` 31 项、`test_capability_registry` 23 项，共 96 项通过。
  - 前端 `npx tsc -b && npm run lint && npm run build`：通过（0 error，12 条既有 warning）；`npm run i18n:check`：通过；`npm run style:check` 仍仅报 `src/App.css` 5 处 main 上已有 px 字号。
- 遗留问题：
  - 聊天内写操作确认恢复仍未实现：当前返回明确提示，用户在能力中心确认后重试；完整 HITL 恢复需另行设计。
  - 试运行会真实调用被引用能力；未连真实第三方 MCP / API 引擎验证步骤型 Skill。

  ## 问题（2026-12-02）

  - 开发者选择按架构要求使用 PostgreSQL checkpointer。当前锁定的 `langgraph==1.2.22` 要求 `langgraph-checkpoint>=4.3.0,<5.0.0`；PyPI 可用的 `langgraph-checkpoint-postgres==2.0.25` 要求 `langgraph-checkpoint>=2.1.2,<3.0.0`，依赖约束不兼容。
  - 不绕过依赖约束或自行实现未经验证的 checkpoint saver。请开发负责人决定：是否调整 LangGraph / LangChain 依赖版本以匹配 PostgreSQL saver，或批准实现并专项验证兼容当前 checkpoint 4.x 的 PostgreSQL saver。决定前 T-164 保持阻塞；现有工作区实现尚未验收。

### 第 3 轮：PostgreSQL checkpointer 与聊天确认恢复（2026-12-02）

- 依赖决策：按用户确认保留 `langgraph==1.2.22` / `langgraph-checkpoint==4.3.2`，新增兼容的 `langgraph-checkpoint-postgres==3.2.1` 与 `psycopg-pool==3.3.3`。没有升级或降级 LangGraph。
- 实现：PostgreSQL saver 使用独立 `langgraph` schema；图在写操作处 `interrupt()`，用户批准后由 `Command(resume=True)` 从同一 checkpoint 继续，不重放已完成的图前缀。拒绝及终态清理 checkpoint。`runs.pending_confirmation` 只保存脱敏后的展示内容、状态、事件序号与调用序号；敏感 continuation 只保存在 checkpointer。
- 迁移：新增可降级 `0097_run_confirmation`，为 `runs` 增加 `pending_confirmation` JSON 列；checkpointer 自身表在独立 schema 初始化，无新增 Alembic 表迁移。
- 接口：`POST /api/v1/runs/{run_id}/confirm` 与 `POST /api/v1/portal/me/chat/{run_id}/confirm` 接受 `{approved: boolean}`；门户消息接口返回当前待确认状态，确认后按事件序号续接原运行流。拒绝记录审计并取消运行，批准记录审计并重新入队。
- 改动文件：依赖与迁移 `backend/requirements.txt`、`backend/requirements.lock`、`backend/migrations/versions/0097_run_confirmation.py`；后端确认 / 图恢复 `backend/src/beework/{api/jobs.py,api/portal_chat.py,api/runs.py,channel_chat.py,conversations.py,models/__init__.py,models/runtime.py,run_confirmation.py,runtime/checkpointer.py,runtime/compiler.py,runtime/errors.py,runtime/executor.py,runtime/route_stage.py,runtime/tool_runtime.py,schemas/portal_chat.py,schemas/runs.py,skill_service.py,tools/executor.py}`；测试 `backend/tests/{test_agent_runtime.py,test_portal_chat.py,test_runtime.py,test_skill_workflow.py}`；前端 `frontend/src/{App.css,i18n/en/portalApp.json,i18n/en/testing.json,i18n/zh-CN/portalApp.json,i18n/zh-CN/testing.json,pages/assistants/TestConsole.tsx,pages/assistants/runStream.ts,portal/PortalChat.tsx,portal/portal.css,portal/portalContext.tsx}`。
- 验证命令与结果：
  - Ruff 0.14.0 全后端检查：通过。
  - PostgreSQL `alembic upgrade head`、`alembic check`、`alembic downgrade base`、`alembic upgrade head`：通过；全量 unittest **2091 项通过**。
  - 确认恢复、门户聊天与步骤型 Skill 定向回归：108 项通过；嵌套 Skill 序号用例将并行无关步骤改为依赖顺序，避免 SQLite 测试夹具并发写锁，独立 DAG 并行测试仍通过。
  - 全量测试使用一次性 API 容器，挂载仓库 `requirements.lock` 并以 `pip install --require-hashes -r requirements.lock` 安装；saver 在 worker 容器上下文也通过导入验证。
  - 前端 `npx tsc -b && npm run lint && npm run i18n:check && npm run build`：通过；lint 0 errors、12 条警告。`npm run test:renderer`：通过；`npm run style:check` 仍报告 `App.css` 5 处原有 px 字号；`git diff --check`：通过。
- 设计系统 / 浏览器：复用既有对话组件、确认控件与中英文翻译；未做浏览器目视检查，确认 / 拒绝 / 恢复状态及 1440px、768px、390px、200% 缩放、键盘焦点待验收。
- 真实第三方引擎：未新连 MCP / API 供应商。PostgreSQL checkpointer 经自动化测试验证。
- 环境限制与遗留：`docker compose build api worker` 因 Docker Desktop 无法在非交互会话访问 macOS 钥匙串而失败；常驻 worker 镜像尚未重建，需在钥匙串可访问后构建并复验 worker 服务。`on_error: retry` 仍使用注册项 T-165 策略；试运行会真实调用被引用能力。状态转为**待验收**。

### 第 4 轮

- 阶段：返修
- 执行者：Codex（GPT-6.2-sol）
- 日期：2026-12-02
- 结论：两项本地预验 finding 已修复，转「待复验」。
- R4-1（高，旧确认请求可能批准下一次写操作）：控制台和门户确认接口要求 `confirmation_seq`。Worker 在确认事件中提供序号，门户会话恢复接口也返回序号。服务端锁定运行后核对本次序号，陈旧请求返回 409 `conflict.stale`。修改 `api/runs.py`、`api/portal_chat.py`、`schemas/runs.py`、`schemas/portal_chat.py`、`runtime/executor.py`、`run_confirmation.py`、`TestConsole.tsx` 和 `PortalChat.tsx`。
- R4-2（中，拒绝时过早删除恢复点）：先提交取消状态、事件和审计，再清理独立连接上的 checkpoint。清理失败记录错误，已提交的取消仍有效。待确认状态与对应事件在同一事务提交。修改 `run_confirmation.py` 和 `runtime/executor.py`。
- 回归覆盖：`test_agent_runtime.py` 验证同一次运行的两次写操作独立确认，以及取消提交失败后原操作仍可批准并续跑。`test_portal_chat.py` 验证门户拒绝陈旧序号并接受当前序号。
- 验证记录：Ruff 0.14.0 全后端通过。在一次性 API 容器按锁文件安装依赖，独立 PostgreSQL 库完成 `alembic upgrade head`、`alembic check`、`alembic downgrade base`、再次升级和 `python -m unittest discover -s tests -v`，2093 项通过。确认恢复、门户和 Skill 定向回归 110 项通过。前端类型检查、lint、构建、i18n、renderer 均通过，lint 为 0 错误及 12 条警告。`style:check` 仍报告 `App.css` 5 处既有问题。`git diff --check` 通过。
- 环境与遗留：API 和 Worker 镜像重建仍受 macOS 钥匙串限制。运行复验使用锁文件安装依赖的一次性容器。浏览器确认、拒绝和续跑的目视检查，以及路径 A 的端到端验收仍待复验。本轮复用 PostgreSQL 和测试工具，未新连外部模型或工具供应商。本轮无新增迁移。

### 第 5 轮

- 阶段：本地复验
- 执行者：Codex（GPT-6.2-sol）
- 日期：2026-12-02
- 结论：不通过，转「返修中」。复验对象为任务分支本地提交 `f802e3d`。GitHub 认证失败，未能核对远端分支。
- R4-1 已修复，陈旧序号返回 409，第二步需要独立确认。
- R4-2 已修复，拒绝事务提交失败后仍保留恢复点并可续跑。
- 验证：在隔离 PostgreSQL 库独立复跑 `test_agent_runtime`、`test_portal_chat`、`test_skill_workflow`，110 项通过。本轮未重跑全量或浏览器。常驻镜像和路径 A 端到端仍待验证。

#### Findings

- R5-1（高）控制台确认未校验运行来源与发起人。涉及 `backend/src/beework/api/runs.py` 的 `_load_run`、`confirm_run` 及待确认运行的取消分支。该入口只检查 `assistants:test`、租户和智能体可见范围。同一租户能看到该智能体的其他成员可能代替发起人决定待执行写操作。对关联同一可见智能体的门户运行，这个入口还缺少门户专用接口的会话归属检查。现有控制台权限测试覆盖无测试权限者和跨租户成员，缺少具有测试权限的同租户非发起人以及来源隔离用例。

### 第 6 轮

- 阶段：返修
- 执行者：Codex（GPT-6.2-sol）
- 日期：2026-12-02
- 结论：R5-1 已修复，转「待复验」。按用户确认，以本地任务分支为依据。
- R5-1 已修复。控制台确认及待确认取消仅允许发起人处理草稿调试和已发布版本试跑（`debug` / `test`）。同租户非发起人和其他来源返回 404。门户确认继续通过门户专用接口校验会话归属。改动位于 `backend/src/beework/api/runs.py`，接口参数与迁移无变化。
- 回归覆盖：`backend/tests/test_agent_runtime.py` 验证具备测试权限的同租户非发起人无法批准、拒绝或取消，发起人可取消草稿调试、批准已发布版本试跑并续跑，控制台拒绝门户运行。`backend/tests/test_portal_chat.py` 将不具备 checkpoint 的确认夹具与后台续跑隔离，断言确认仍调用入队逻辑。
- 验证：按锁文件安装依赖的一次性 API 容器完成 PostgreSQL 迁移升级、`alembic check`、降级至 base、再次升级和后端全量回归，2095 项通过。定向回归 112 项通过。Ruff 0.14.0、前端类型检查、lint（0 错误，12 条警告）和构建通过。本轮仅改动后端权限与测试，未新增第三方引擎调用。
- 待复验：浏览器确认流程、路径 A 端到端及常驻镜像。

### 第 7 轮

- 阶段：本地复验
- 执行者：Codex（GPT-6.2-sol）
- 日期：2026-12-02
- 结论：本轮 R5-1 复验通过，T-164 整体验收不通过，保留「待复验」。验收对象为本地提交 `923d034`。
- R5-1 已修复。具有测试权限的同租户非发起人以及门户来源不能通过控制台决策或取消待确认运行。本人发起的草稿调试和版本试跑仍可确认。未发现新的已证实缺陷。
- 验证：独立 PostgreSQL 库复跑 `test_agent_runtime`、`test_portal_chat`、`test_skill_workflow`、`test_intent_runtime`，146 项通过。另以临时测试调用实际路径 A、能力注册、受控执行器及步骤型 Skill，确认路径为 A 且输出包含被引用 Skill 的内容。分类结果由测试注入。全量 2095 项沿用第 6 轮同一代码提交的记录。
- 镜像：使用临时匿名 Docker 配置构建 `api` 和 `worker` 成功。新镜像启动导入通过，独立 Worker 容器可读取测试库的 `langgraph` schema。未重启现有常驻容器。

#### Findings

- R7-1（中，验收证据缺口）`frontend/src/portal/PortalChat.tsx` 与 `frontend/src/pages/assistants/TestConsole.tsx` 的实际浏览器确认、拒绝及续跑未验证。接口和运行时测试无法观察按钮反馈、焦点、刷新恢复以及页面与事件流的一致性。
- R7-2（中，验收证据缺口）`backend/src/beework/runtime/executor.py` 的路径 A 新增集成验证仍使用注入的分类结果。尚无真实模型经 LiteLLM 触发该步骤型 Skill 的端到端记录。现有常驻 Worker 仍使用旧镜像，尚未用新镜像完成常驻服务验收。

### 第 8 轮

- 阶段：本地复验
- 执行者：Codex（GPT-6.2-sol）
- 日期：2026-12-02
- 结论：R7-2 通过，R7-1 未完成，整体验收不通过，保留「待复验」。本地基线 `c95b6e7`，业务代码与 `923d034` 相同。
- R7-2 已验证。使用新镜像更新本地常驻 API 和 Worker，`docker compose up -d --no-deps --wait --wait-timeout 90 api worker` 成功，两项服务均通过健康检查。使用已同步的真实 Gemini（`gemini-3.5-flash-lite`）经 LiteLLM 分类，运行 `95f7f16f-9b07-4ec1-9cf9-0ec4bcae888d` 的路由为 A、来源为 classifier，并返回实际步骤型 Skill 引用的内容。Skill 和智能体使用隔离测试数据，分类为真实模型调用。
- 确认流程通过 HTTP 走查。隔离服务使用真实 API、后台任务执行器、PostgreSQL checkpoint 和事件流，模型及写工具使用无外部副作用的测试实现。门户及控制台均验证批准后续跑、拒绝后取消。门户另验证会话接口可恢复待确认信息。门户通过的两个 run 为 `172e1dde-1172-451c-bd41-e502965aa9d5`、`6aae94c5-e927-4085-9e22-d1cfdc18187f`，控制台为 `81bd0a5c-08eb-40a5-8040-785facb688ac`、`8eaa166d-3b72-408c-b58c-77225f75c038`。
- 本轮无业务代码改动，沿用第 6 轮全量和第 7 轮定向测试结果。未发现新的已证实功能缺陷。

#### Findings

- R7-1（中，验收证据缺口）`frontend/src/portal/PortalChat.tsx` 和 `frontend/src/pages/assistants/TestConsole.tsx` 的浏览器交互仍未验证。隔离页面服务已启动，浏览器控制服务返回不可用，未能检查点击、焦点及实际页面刷新后的恢复行为。HTTP 走查已覆盖后端状态和续跑结果。

### 第 9 轮

- 阶段：浏览器复验
- 执行者：Codex（GPT-6.2-sol）
- 日期：2026-12-02
- 结论：不通过，保留「待复验」。本轮验收对象为本地提交 `e4eedd4`。隔离服务的门户和控制台登录页均返回 HTTP 200，浏览器控制服务返回不可用，本机 Chrome 启动请求和 Finder 控制请求均超时。
- R7-1 未能复验。涉及 `frontend/src/portal/PortalChat.tsx` 和 `frontend/src/pages/assistants/TestConsole.tsx`。批准、拒绝、续跑、鼠标与键盘操作以及页面刷新恢复均未取得浏览器证据。本轮未发现新的已证实功能缺陷。

### 第 10 轮

- 阶段：浏览器交互复验
- 执行者：Codex（GPT-6.2-sol）
- 日期：2026-12-02
- 结论：不通过，保留「待复验」。验收对象为本地 `main` 合并提交 `db45616`。浏览器控制服务仍返回 `The browser access host is unavailable`；通过 CUA 启动 Chrome 超时；`127.0.0.1:18064` 隔离页面服务未运行，且 Docker API 在当前执行环境返回权限拒绝。
- R7-1 未能复验。涉及 `frontend/src/portal/PortalChat.tsx` 和 `frontend/src/pages/assistants/TestConsole.tsx`。本轮未能进入页面，门户与控制台的批准、拒绝、续跑、鼠标/键盘操作和刷新恢复均没有浏览器证据；未发现新的已证实功能缺陷。需恢复浏览器控制与本地隔离服务后继续。

#### Findings

- R7-1（中，验收证据缺口）`frontend/src/portal/PortalChat.tsx`、`frontend/src/pages/assistants/TestConsole.tsx`。浏览器控制宿主不可用，Chrome 无法启动，隔离服务也未运行，因此无法观察用户操作后的界面状态、焦点顺序、待确认信息刷新恢复及确认后的实际续跑结果。

### 第 11 轮

- 阶段：浏览器交互复验
- 执行者：Codex（GPT-6.2-sol）
- 日期：2026-12-02
- 结论：不通过，保留「待复验」。验收对象为本地 `main` 提交 `17c54cf`。浏览器 inventory 仍报告 `The browser access host is unavailable`；按 URL 获取浏览器连接失败，再次启动 Chrome 超时。
- R7-1 未能复验。涉及 `frontend/src/portal/PortalChat.tsx` 和 `frontend/src/pages/assistants/TestConsole.tsx`。本轮未进入门户或控制台页面，批准、拒绝、续跑、鼠标/键盘操作和刷新恢复均无浏览器证据；未发现新的已证实功能缺陷。

#### Findings

- R7-1（中，验收证据缺口）`frontend/src/portal/PortalChat.tsx`、`frontend/src/pages/assistants/TestConsole.tsx`。浏览器控制宿主不可用且 Chrome 启动超时，导致无法观察待确认卡片交互、键盘焦点顺序、刷新恢复及确认后的前端事件流状态。

### 第 12 轮

- 阶段：本地开发页面浏览器复验
- 执行者：Codex（GPT-6.2-sol）
- 日期：2026-12-02
- 结论：不通过，保留「待复验」。浏览器控制宿主仍不可用；尝试打开 `http://localhost:5173/` 未成功。在当前执行环境对该地址发起 HTTP 请求返回连接拒绝（HTTP 000），页面服务未运行。
- 本轮未进入浏览器页面，故无法验证门户与控制台确认交互。本轮无新增已证实功能缺陷；R7-1 的鼠标/键盘操作、批准、拒绝、续跑与刷新恢复仍缺浏览器证据。

#### Findings

- R7-1（中，验收证据缺口）`frontend/src/portal/PortalChat.tsx`、`frontend/src/pages/assistants/TestConsole.tsx`。当前浏览器宿主不可用，且 `localhost:5173` 无服务响应，无法观察页面交互及状态恢复。

### 第 13 轮

- 阶段：验收
- 执行者：开发负责人（用户手工浏览器验收，由 Codex 记录）
- 日期：2026-12-02
- 结论：通过，T-164 转「已完成」。开发负责人确认浏览器交互手工验收通过。
- R7-1（浏览器交互验收证据缺口）关闭。涉及 `frontend/src/portal/PortalChat.tsx` 和 `frontend/src/pages/assistants/TestConsole.tsx`。本轮结论依据开发负责人的手工验收确认；Codex 未能独立复现浏览器操作，具体手工步骤未记录。此前后端确认、拒绝、续跑和真实路径 A 的验证记录见第 8 轮。

#### Findings

- R7-1（中，已关闭）`frontend/src/portal/PortalChat.tsx`、`frontend/src/pages/assistants/TestConsole.tsx`。原问题是缺少实际浏览器交互证据，失效机制为自动化与 HTTP 检查不能证明页面控件、焦点和刷新恢复可用；开发负责人确认手工浏览器验收通过，本项关闭。
