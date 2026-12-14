# T-197 主会话改造（PLAN WP-01）

**版本**：MVP　**状态**：界面整合待验收；M2-01 待复验

由派单 032 注册，038c 第 2 轮按[新版 PLAN](./PLAN-beework-workbench-portal-console.md)同步。PRD 口径以 PLAN 第一节为准。

## 依赖与外部条件

- 本仓前置：T-197/WP-01-P、T-197/WP-01-M。
- 外部条件：原型 v6 与推荐排序期望待产品确认。

## 与 T-142/T-143 的关系

T-197 以 [T-142](./T-142-employee-portal-shell.md#完成记录2026-11-11claude-sonnet-55) 和 [T-143](./T-143-portal-conversations-projects.md#完成记录2026-11-11claude-sonnet-55) 已交付的员工门户布局为基线。T-142 交付了 `/portal/*` 独立布局、员工登录页、门户首页和响应式侧栏。T-143 在该外壳上交付了以新对话为首页的布局、流式对话页、侧栏的置顶与最近会话列表、搜索页和项目列表及详情页。

本任务在既有布局上做以主会话为中心的改造，范围限于以主会话作为首页，以及侧聊、任务中心、确认中心、能力卡和跨端派发入口在主会话体验中的布局与衔接。既有布局中超出上述范围的部分不在本任务内。

## 目标、范围与验收

**WP-01 主会话改造**（MVP）：首页落点改主会话：晨间简报、派活入口、执行汇报、能力卡片区（助理推荐排序，标注云端可跑 / 需派本地）。
- 前置交付物 WP-01-P：现有门户入口清单（路由 → 保留/迁移/下线 → 对应能力在主会话的位置），开工前完成。
- 前置交付物 WP-01-M：切换主会话后既有会话、项目、历史、搜索、个人设置、应用库与企业 AI 兼容模式的接续清单；以现有企业 AI 兼容语义为基线，列明可直接复用与需补映射的数据。
- AC-WP01-1 老功能入口页下线：访问旧路由 → 重定向到主会话，无 404、无死链。
- AC-WP01-2 WP-01-P 清单中每个入口逐项有用例，能力在主会话可达。
- AC-WP01-3 能力卡排序：FX-WP-CARD-1：固定待办与场景元数据，推荐服务返回有序卡片 ID [C2, C1]，门户须按 C2（需派本地）、C1（云端可跑）展示，留响应与截图。此用例验证展示与标注；固定业务输入应由助理生成的排序及同分规则待产品确认（第十一节）。
- AC-WP01-4 按 WP-01-M 的样本检查：升级前已有会话、项目、历史在升级后可见、可续接；样本检查结果写入完成记录。
- AC-WP01-5 预置兼容模式的租户、既有会话及指定智能体；切换主会话后以同一 session_id 续聊，仍使用兼容配置及授权范围。映射缺失、目标下架或调用失败分别验证：展示可识别的失败与恢复路径，历史保留，无静默切换或重复消息；留旧/新会话 ID、模式、实际路由目标与运行 trace。

适用 PLAN 第五节的分组说明、第八节页面映射及第九节验收总则。涉及写操作，逐接口记录成功、校验失败、无权与跨租户用例及留证。产品待确认问题按第十一节及 合作应用 PLAN 第九节关闭。

## 子交付物登记

依赖点名子编号时，以该子项完成为准。联合验收和发布项各自签收。

| 编号 | 交付物 | 期次 | 本仓前置 | 外部条件 | 状态 |
|---|---|---|---|---|---|
| T-197/WP-01-P | 既有入口清单 | MVP | — | Leo 2026-12-07，按清单建议处置 | 已确认（Leo 2026-12-07，按清单建议处置） |
| T-197/WP-01-M | 既有数据与兼容模式接续清单 | MVP | — | 既有门户接续基线 T-143、T-183 | 待验收 |

## 不在范围

范围以 PLAN 对应期次和第一节 PRD 口径为界。TA-FE / TA-BE 由 合作应用 仓交付。

## WP-01-P 既有入口清单

按 `main` 的 `frontend/src/App.tsx`、`frontend/src/portal/PortalApp.tsx` 及各页面登记。Leo 于 2026-12-07 确认按下表建议处置并开工。用例由持有效门户席位的员工执行，另注明的例外按该行准备账号或状态。

| 现有路由或入口 | 建议处置及主会话位置 | 验收用例与证据 |
|---|---|---|
| `/portal`，品牌链接与「新对话」 | 首页迁移到主会话。品牌回首页，独立新建入口承接现有新对话行为 | 从其它入口点击品牌及新建，分别核对落点、输入区和会话 ID，留 URL 与截图 |
| `/portal?app=:appId` | 保留应用直达参数，应用库和主会话中的应用入口复用 | 分别打开本人可用及不可用的应用链接，核对所选应用及授权反馈，留 URL 与运行目标 |
| `/portal/c/:conversationId`，置顶与最近历史 | 保留会话深链，主会话侧栏承接历史 | 从置顶、最近及旧书签打开同一会话。核对 ID、消息及导航开关；他人或跨租户的历史不得可见，留 URL 与响应 |
| `/portal/search` | 搜索入口迁入主会话侧栏，旧路由重定向到主会话 | 打开旧书签及新入口，以标题关键词找到既有会话。关闭搜索开关后检查界面及 API，留跳转和查询响应 |
| `/portal/projects` | 建议保留项目列表，主会话侧栏可达 | 从旧书签与侧栏分别打开既有项目列表。关闭项目开关后检查界面及 API，留列表响应与截图 |
| `/portal/projects/:projectId` | 建议保留项目详情深链，避免丢失具体项目定位 | 打开升级前书签，核对原项目 ID、已有对话及新对话归属，留详情响应 |
| `/portal/apps` | 建议保留应用库，主会话的能力区或侧栏可达 | 打开旧书签并从主会话进入应用库，检查仅显示授权应用，点击后核对新会话应用 ID，留目录和发送响应 |
| `/portal/profile` | 建议保留个人中心与账号菜单入口 | 从旧书签与账号菜单打开，核对既有设置、默认应用及允许修改的字段，留脱敏响应 |
| `/portal/login` | 保留认证入口，成功后回主会话；保护深链的认证流程沿用外壳 | 未登录访问登录页与会话深链，核对登录后落点及授权，留 URL 与截图 |
| `/portal/*` 未匹配回退 | 保留兜底跳转；产品确认退役的路由按 AC-WP01-1 跳转 | 打开未知地址及已批准退役的旧书签，核对重定向、最终 URL 和返回行为 |
| 席位申请、退出、返回控制台 | 外壳能力，沿用席位页与账号菜单 | 用无席位员工、普通员工和拥有控制台权限的成员检查相应入口，留席位状态和跳转 |

## WP-01-M 既有数据与兼容模式接续清单

| 数据 | 可直接复用 | 主会话改造所需映射与样本 |
|---|---|---|
| 会话、消息和历史 | T-143 门户 `Conversation`、消息序号、置顶、标题及本人查询。SV-02 `session_id` 等于原会话 ID | 旧深链与侧栏使用同一 ID，按原序读取。预置一条已置顶会话与另一条近期会话，核对升级前后的 ID、消息序号、续聊增量及搜索命中；主会话如何在已有会话中选取落点待确认 |
| 项目 | 原项目 ID、会话 `project_id` 与项目查询 | 预置项目及其对话，核对详情深链及续聊归属。项目导航按原开关 |
| 搜索 | 原会话查询及租户开关，无单独搜索数据迁移 | 新入口共享既有查询与结果链接；预置命中和不命中的标题，核对本人筛选与禁用行为 |
| 个人设置 | 原个人中心接口与偏好（含 `default_app_id`） | 账号菜单承接；检查默认应用、个人设置与租户开关在升级前后相同 |
| 应用库 | 原应用 ID、上架与可见范围、应用模式及 `portal_app_id` | 应用库点击使用既有应用 ID；能力卡来源、卡片 ID 和云端/本地执行目标须有明确服务端映射。预置可用、范围外及已下架应用，记录目录、历史和发送结果 |
| 企业 AI 兼容模式 | T-183 已发布 `mode`、`legacy_assistant_id`，旧会话的 `assistant_id`、`portal_agent_snapshot` 中冻结的版本。SV-02 发送复用 `portal_chat.run_chat` | 预置兼容租户、指定智能体和已有会话，沿用同一 `session_id` 续聊。分别注入缺快照或缺版本、目标失效及运行失败，核对可辨别错误、历史保留、可恢复路径与无重复发送。记录旧/新 ID、模式、实际智能体及版本、运行 ID/trace；重试用相同 `client_message_id` 验证 SV-02 的去重 |

交互接线可复用已合入的 SV-01 `GET /api/v1/device-tasks/devices`、`GET/POST /api/v1/device-tasks` 与 `GET /api/v1/device-tasks/{task_id}`，以及 SV-02 `/api/v1/cross-end/sessions`、`/api/v1/cross-end/confirmations` 和任务审计接口。门户本地类动作由服务端任务协议提交到本人 Workbench 设备。SV-02 发送接口当前返回 JSON，支持新会话的 `project_id`。门户聊天支持 SSE 和 `attachment_ids`，接入统一会话时需保留这些能力及兼容版本语义。

## 完成情况

> 以下内容只追加、不得覆盖或删除以往轮次。阶段结束时由执行该阶段的 Agent 按第 1、2、3……轮追加记录，并同步更新看板状态。

（尚无记录，状态：待开发。）

### 第 1 轮

- 阶段：038c 第 2 轮返修，任务规格同步
- 执行者：Codex（GPT-6）
- 日期：2026-12-04
- 结论：规格与看板已按新版 PLAN 同步，待文档复验；业务任务状态保持待开发。
- 记录：更新本页范围、依赖、分期和验收要求。仅文档，无迁移或接口实现，无真实第三方引擎实跑。

### 第 2 轮

- 阶段：088-r5 开发前置盘点
- 执行者：Codex（GPT-6）
- 日期：2026-12-06
- 结论：WP-01-M 清单提交验收。WP-01-P 已登记候选处置和用例，待产品确认。WP-01 按规格标为阻塞。
- 记录：更新本文件、看板和 `docs/development-status.md`。无页面、API、迁移或 Workbench 代码改动。主会话改造、升级样本浏览器验收、FX-WP-CARD-1 留证及真实设备联验尚未执行。沙箱拒绝写入 `.git`，未创建 `task/T-197-wp01`，文档留在工作区，无提交、推送或合并。
- 验证：前端 `npx --no-install tsc -b`、`npm run lint`、`npm run build` 基线通过。Lint 12 条既有警告、0 错误，构建有包体告警。后端在 `main` 的 `ad516e2` 快照执行 `test_portal_chat`、`test_portal_builtin_chat`、`test_portal_profile`、`test_cross_end`、`test_device_tasks`、`test_device_tasks_postgres`，最终合计 112 项通过、4 项 PostgreSQL 跳过。首轮有 1 项模块加载错误，预加载 `beework.api` 后该模块 42 项全过。沙箱禁止访问 Docker socket，未运行 PostgreSQL 全量和迁移检查，未连接真实第三方引擎。

### 第 3 轮

- 阶段：113 WP-01 开发
- 执行者：Codex（GPT-6）
- 日期：2026-12-07
- 结论：主会话实现与可执行的定向验证已交付，状态待验收。环境验收项见完成记录。
- 记录：隔离克隆 `local-artifacts/beework-113-wp01`，分支 `task/T-197-wp01`，基线 `1a92980`。产品确认、路由、首页、能力卡、路由及渲染验证、存量会话接续分批提交。WP-01-M 的样本证据见下。

### 第 4 轮

- 阶段：同会话 Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-07
- 结论：通过。
- Findings：无待返修项。复核了深链权限、失效应用反馈、发送重放、持久状态与路由开关。环境限制及既有样式检查失败列入完成记录。任务继续待验收。

### 第 5 轮

- 阶段：129 返修
- 执行者：Codex（GPT-6）
- 日期：2026-12-08
- 结论：已修复 122 验收的中危 M2（AC-WP01-5），前端定向验证通过，状态待复验。
- 记录：M2 见提交 `e73e221`。修改 `frontend/src/portal/PortalChat.tsx`、`frontend/src/portal/portalContext.tsx` 及中英文门户词条，新增 `frontend/tests/check-portal-chat.tsx`、运行脚本和测试依赖。验证范围与环境未验项见 129 完成记录。

### 第 6 轮

- 阶段：129 Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-08
- 结论：通过。状态待复验。
- Findings：无。核对首条消息路由交接、已有会话历史、显式发送、发送期间新草稿和传输中断同键重放。

### 第 7 轮

- 阶段：141b 返修
- 执行者：Codex（GPT-6）
- 日期：2026-12-08
- 结论：已修复 134 复验遗留的中危 M2-01，状态待复验。
- 记录：确认续跑收到 provider 或 relay 终态错误后可恢复该运行的原输入。前端改动为 `frontend/src/portal/PortalChat.tsx`、`portalContext.tsx` 和 `frontend/tests/check-portal-chat.tsx`。历史接口及关联用例改动为 `backend/src/beework/api/portal_chat.py`、`backend/src/beework/schemas/portal_chat.py` 和 `backend/tests/test_portal_chat.py`。代码与测试提交 `8dabc5c`。

### 第 8 轮

- 阶段：141b Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-08
- 结论：通过。状态待复验。
- Findings：无。核对新会话路由切换、从历史接回待批准或已批准的运行、按运行匹配原消息、新草稿保护、取消和成功分支，以及主动重发的请求次数与幂等键。

### 第 9 轮

- 阶段：界面整合开发
- 执行者：Codex（GPT-6）
- 日期：2026-12-14
- 结论：界面整合交付，转待验收。
- 记录：侧聊与普通门户会话及历史接通，顶部工具栏承接派活、侧聊、任务与确认入口。前端 31 项、Chrome 4 组、PostgreSQL 2,413 项均通过。

### 第 10 轮

- 阶段：界面整合 Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-14
- 结论：通过。状态待验收。
- Findings：无。核对侧聊独立保存、关闭时恢复原会话草稿、历史回开、派活成功后的任务详情、确认卡片与任务详情衔接、键盘焦点及窄屏布局。

## 问题

1. **已确认（Leo 2026-12-07，按清单建议处置）**：按 WP-01-P 的书签去留与入口位置开工。原型 v6 版本及页面 ID 继续按 PLAN 第八节登记。
2. RVW-16 待确认真实智能体推荐结果及同分顺序。FX-WP-CARD-1 已约定展示顺序 C2、C1，仍需明确生产推荐、晨间简报的数据来源及本地卡片与可派发动作的映射。

## 完成记录（113，2026-12-07）

### 改动、接口与迁移

- 页面与导航：`frontend/src/portal/` 的路由、搜索、会话、上下文与类型，以及 `frontend/src/pages/portal/` 的主会话、能力卡与布局。中英门户词条同步。
- 服务端：`api/portal_main.py`、`schemas/portal_main.py` 新增持席员工读取接口 `GET /api/v1/portal/me/capability-cards`。`api/portal.py`、`schemas/portal.py` 补充默认入口模式和就绪状态。门户历史增加可解释的只读原因。
- 跨端：派活、任务读取使用 SV-01，旁聊会话和确认列表使用 SV-02。WP-01 的确认中心为列表及关联系统任务详情入口，审批动作随 WP-03 交付。门户发送继续使用现有 SSE 和附件接口，`api/cross_end.py` 复用原有 `client_message_id` 记账及运行事件重放。同键重试复用原运行，续聊审计记为 `cross_end.message_sent`。
- 原始页签、数据表与迁移：无新增迁移。保留席位页、账户菜单和既有认证外壳。无指定会话 ID 时首页进入空白主会话，在旧书签及历史入口继续使用原会话 ID。
- 验证用例：`backend/tests/test_portal_main.py`、共享夹具 `backend/tests/fixtures/FX-WP-CARD-1.json`、`frontend/tests/check-portal-main.tsx` 与运行脚本 `frontend/scripts/check-portal-main.mjs`。

### AC 自评

| 验收项 | 本轮证据 |
|---|---|
| AC-WP01-1 | 路由矩阵通过。`/portal/search` 与未知子路由均以 replace 跳 `/portal`，搜索在侧栏沿用既有查询与租户开关。 |
| AC-WP01-2 | 路由矩阵核对主会话、应用直达、会话深链、项目列表及详情、应用库、个人中心与登录回跳，并验证关闭项目／应用库后的落点。席位、退出、返回控制台复用外壳。菜单点击、登录流程与 5173 截图待浏览器验收。 |
| AC-WP01-3 | FX-WP-CARD-1 的 HTTP 响应断言为 `[C2, C1]`。对真实卡片组件的静态渲染断言同序并标为「需派本地」「云端可跑」，另用反向序验证页面完全服从响应顺序。截图未验。 |
| AC-WP01-4 | 持席员工样本覆盖旧置顶会话、另一条近期会话、原项目 ID 和按标题搜索，门户及 SV-02 的消息 ID 与序一致。个人设置及 `default_app_id`、应用授权范围、下架历史和项目导航开关由 088 回归覆盖。 |
| AC-WP01-5 | 兼容指定智能体按同一 session_id 和冻结版本续聊。附件同键重试复用原运行及消息，变载荷返回 409。缺快照、缺版本、目标停用与运行失败分别验证，历史保留。无 CSRF 拒绝，同租户他人和跨租户访问门户会话均返回 404。真实 Langfuse trace 未验。 |

兼容样本（临时 SQLite 数据）：旧、新 session_id 均为 `a3ba2112-af04-4c5f-ae26-8bf11c1f1ad6`，模式 `legacy_assistant`，实际智能体 `bcffbfb9-1399-4226-9add-d5f3098104a8`，冻结版本 `65f576fa-2e13-4163-9718-046a5d5c634a`。原运行 `3efab87f-7e7d-4f2e-955f-95d770d0eba4`，续聊及重放运行均为 `f784d491-5822-47eb-a8d4-cdeb135dacf3`，SSE 最终事件为 `done`。测试使用本地脚本模型，Langfuse trace URL 为空。

### 验证命令与结果

- 后端 Ruff 0.14.0 `check .` 通过。定向 unittest 在预加载 `beework.api`、SQLite 与 Valkey 不可用时的数据库轮询路径下执行。最终按模块独立复跑，共 117 项通过、5 项 PostgreSQL 跳过。
  - 088 基线 112 项通过：`test_portal_chat` 42、`test_portal_builtin_chat` 6、`test_portal_profile` 14、`test_cross_end` 26、`test_device_tasks` 24。
  - `test_portal_main` 新增 5 项通过。初次合跑的附件测试未配置本地测试扫描器，已复用仓库的测试扫描器夹具并复跑通过。
  - 当前基线的 `test_device_tasks_postgres` 跳过 5 项。较 088 记录多一项 BC-01-B 并发策略测试（`66afd33`）。
  - 命令（从 `backend` 目录）：`PYTHONPATH=src:tests python -c 'import beework.api, unittest; unittest.main(module=None)' -v <测试模块>`。Valkey 指向未监听的本地 Unix socket，触发数据库轮询回退。
- 前端 `npx --no-install tsc -b`、`npm run lint`、`npm run build`、`npm run i18n:check`、`npm run test:renderer`、`node scripts/check-portal-main.mjs` 通过。Lint 10 条既有警告、0 错误，Vite 有包体警告。
- `npm run style:check` 在未修改的 `frontend/src/App.css` 第 5124、5130、5271、5288、5293 行失败。本任务新增和改动区域的字号使用设计令牌。

### 未验与产品待确认

- PostgreSQL 全量（含迁移升降级、`alembic check` 与 PostgreSQL 专用测试）未验（沙箱限制）。`docker compose up -d`、`./scripts/test-postgres.sh` 与容器内前端三项检查均被 Docker socket 权限拒绝，前端三项改用隔离克隆的原生进程通过。
- 真实 Workbench 设备派活、执行、结果及确认联验未验（沙箱限制）。本轮派活使用现有协议的 `file.read`。
- 浏览器验收未验（沙箱限制）。本地监听被拒，未检查 5173、1440／768／390px、200% 缩放、键盘和焦点、对比度及 FX-WP-CARD-1 截图。
- 网关联验和真实第三方引擎未验（沙箱限制）。Docker socket 拒绝 `check_gateway_e2e.py`，未连真实 LiteLLM、Dify 或 Langfuse。
- **占位规则，待产品确认**：晨间简报暂显示 SV-02 列表返回的本人待确认事项数，正式数据源待定。推荐服务暂按场景元数据排序，授权的本地只读场景在前，其次是推荐应用、其余应用，同档按卡片 ID 排序。生产推荐、同分规则及本地场景映射待产品确认。原型 v6 页面 ID 与覆盖情况待补。

## 完成记录（129，2026-12-08）

- **根因。** 发送时清空输入。已受理运行的 SSE `error` 只保留错误文案，未恢复本次提交的原文。首条消息的路由切换同时卸载了旧输入框。使用同一个 `client_message_id` 重放已失败的运行，只会返回该运行的结果。
- **修复。** 主会话收到 provider 或 relay 的终态错误后恢复原输入，保留空白和换行。首条消息的草稿仅在同一门户实例内随新会话交接一次。发送期间新写的草稿会保留，错误提示提供「将原输入加入草稿」。用户可编辑后主动发送，新请求沿用原会话并使用新 ID。传输中断且未收到终态时仍按同键重放。沿用现有发送、历史与权限接口。无迁移。
- **前端验证。** 容器内 `npx tsc -b`、`npm run lint`、`npm run build` 通过，lint 有既有 10 条警告、0 错误，Vite 有既有包体提示。`npm run test:portal-chat` 通过 4/4，同一组用例在 `main` 基线复跑为 0/4。`npm run i18n:check`、`npm run test:renderer` 和 `node scripts/check-portal-main.mjs` 通过。`npm run style:check` 仍报告 `App.css` 第 5124、5130、5271、5288、5293 行的既有字号问题，本轮无样式文件改动。
- **浏览器验证。** 用 Chrome 和脚本化 SSE 检查 1440、768、390px 以及 1440px 下等效 200% CSS 缩放，共 4 组通过。覆盖中英文、错误提示对比度、横向溢出、键盘发送、恢复操作焦点及编辑重发。FX-WP-CARD-1 的正式截图留待原验收。
- **后端及环境。** 隔离 Compose 通过本地依赖启动步骤，Ruff 0.14.0 通过，`test_portal_main` 5/5 通过。PostgreSQL 通过迁移升级、`alembic check`、降级及再次升级，全量测试截至交付未取得完整结论。隔离 LiteLLM 容器因 OOM 重启，`check_gateway_e2e.py` 两次均未通过连通性检查。本轮未验证真实 provider、Dify、Langfuse trace 或 Workbench 设备。

## 完成记录（141b，2026-12-08）

- **根因。** 首次发送清空了输入框。批准后开启的续跑 SSE 使用独立的终态处理，收到 `error` 时只显示错误并移除确认卡；首次发送的草稿快照没有传给续跑。
- **M2-01 修复。** 在门户实例内按运行 ID 保留发送时的原文。续跑收到 provider 或 relay 终态错误时复用 129 的草稿恢复逻辑。有新草稿时提供「将原输入加入草稿」。重新打开会话时，历史接口把 `pending_confirmation.user_message_id` 指向同一运行已保存的用户消息，恢复的是服务端保存的文本，因此完整刷新后无法还原发送时被裁掉的首尾空白。用户可编辑后在原会话主动重发，使用新的 `client_message_id`。确认成功或取消不会触发恢复。
- **接口与迁移。** `GET /api/v1/portal/me/conversations/{conversation_id}/messages` 新增可空的确认关联字段。使用现有消息与运行的关联；无新增写接口或迁移。代码与测试提交为 `8dabc5c`。
- **前端验证。** 原生运行 `npx --no-install tsc -b`、`npm run lint`、`npm run build` 通过。容器内检查进程被系统终止（137），低并发重试仍被终止。Lint 有既有 10 条警告、0 错误，Vite 有既有包体提示。前端 `npm run test:portal-chat` 9/9；同一组测试在 `main` 基线为 5/9，新增的 4 个恢复场景均失败。`npm run i18n:check`、`npm run test:renderer` 和 `node scripts/check-portal-main.mjs` 通过。`npm run style:check` 仍报告 `App.css` 第 5124、5130、5271、5288、5293 行的既有字号问题，本轮无样式改动。
- **浏览器验证。** 以脚本化 API 与 SSE 在 Chrome 检查 1440、768、390px 及 1440px 下等效 200% CSS 缩放，4/4 通过。覆盖中英文终态错误、键盘批准和重发、恢复操作后的焦点、错误文案对比度及横向溢出。
- **后端与未验项。** Ruff 0.14.0 `check .` 通过，容器内 `test_portal_chat.PortalChatTests` 42/42 通过，含单独复跑的确认及权限用例 2/2。隔离 Compose 启动了本地依赖，PostgreSQL 通过升级、`alembic check`、降级和再次升级，全量测试进程随后被系统终止。隔离 LiteLLM 多次重启，`check_gateway_e2e.py` 未通过网关连通性检查。真实 provider、Dify、Langfuse 与 Workbench 设备未联验。

## 完成记录（界面整合，2026-12-14）

- 顶部工具栏提供派活到设备、侧聊、任务中心和确认中心。派活表单、任务列表和确认列表从顶部展开。桌面右栏仅在选中任务或确认时出现，显示任务详情或确认卡片。窄屏详情随内容单列排列。
- 侧聊以独立新会话打开，占用主聊天区。关闭后回到原会话并恢复草稿。发送过的侧聊走现有门户会话接口，可从左侧历史按原 ID 继续。空侧聊关闭时不创建记录。发送或上传期间暂停切换侧聊，避免中断当前请求。
- 改动文件为 `frontend/src/pages/portal/PortalMainConversation.tsx`、`mainConversation.css`、`frontend/src/portal/PortalChat.tsx`、中英文 `portalApp.json` 和 `frontend/tests/check-portal-chat.tsx`。复用现有门户聊天与历史、设备任务及跨端确认接口。无新增接口或迁移。
- 前端 `npm test` 通过 31 项（边界与渲染安全 20 项、门户聊天 11 项）及组件渲染检查。门户路由与能力卡检查、i18n、本地和 Linux 容器 TypeScript / Lint / 构建、`git diff --check` 均通过。保留既有 10 条 Lint 警告和 Vite 包体警告。全局 `style:check` 仍报告 `App.css` 的 5 处既有字号问题，本次样式使用设计令牌。
- Chrome 使用脚本化 API 与 SSE 走完整门户外壳。在 1440、768、390px 及 1440px 下等效 200% CSS 缩放共 4 组通过。覆盖中英文、键盘打开侧聊、焦点恢复、左侧历史回开、确认卡片至任务详情、派活表单 403 后重试、工具栏控件与焦点对比度、长内容无页面横向溢出。真实 Workbench 设备和第三方模型引擎本轮未联验。
- 本地 Compose 依赖启动及 Ruff 0.14.0 通过。隔离 PostgreSQL 测试库迁移升级、schema 检查、降级、再升级均通过，全量 2,413/2,413 通过，0 失败、0 跳过（663.088 秒）。临时库已清理。
