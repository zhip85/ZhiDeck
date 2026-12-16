# T-204 / 门户应用入口过滤（派单 339 → 任务 412）

**状态**：复验通过，随 338 收尾后按序合入回归修正。

## 派单范围

- 员工门户只显示该租户已启用的应用入口；平台管理员停用应用后入口即消失（能力卡片、AI 应用库、DevAuto 控制台入口三处口径一致）。
- 前置：租户应用管理统一（[T-204/租户已装应用](./T-204-marketplace-tenant-apps.md)，任务 411）。
- 合并部署后以小智科技租户实测启用/停用对照并截图。

## 完成情况

### 第 1 轮

- 阶段：开发（侦察 + 回归断言）
- 执行者：Claude Code（派单 339/340，GLM）
- 日期：2026-12-16
- 结论：服务端过滤已在既有实现中完备，补一条回归断言防退化；转待验收。
- 记录：339 的侦察结论经本轮复核成立——服务端过滤在 T-204/321 已实现且已有回归测试：
  - 能力卡片：`backend/src/zhideck/api/portal_main.py` `capability_cards` 经 `visible_mount(db, membership, user)` 决定是否附加 DevAuto 卡。
  - AI 应用库：`backend/src/zhideck/api/portal_chat.py` `app_library` 经 `visible_mount` 构造 `devauto_entry`；停用即不返回。
  - 控制台数据：`/portal/me/devauto` 由 `_require_active_mount` 守卫，停用返回 404。
  - 前端只渲染服务端返回的条目，无本地兜底。
  - 唯一缺口：`test_portal_main.py` 已断言停用后能力卡片与 devauto 接口消失，但未断言 app-library 中的 DevAuto 入口消失。本轮在 `test_devauto_portal_entries_and_overview_use_the_same_tenant_boundary` 停用分支补 `assertNotIn("devauto", [item["id"] ... library ...])`（库内仍保留聊天应用「员工助手」，按 id 断言而非断言全空）。

## 验证（2026-12-16）

- 定向：`tests.test_portal_main.PortalMainTests.test_devauto_portal_entries_and_overview_use_the_same_tenant_boundary` 通过；整模块 6/6 通过（独立库 `beework_t412`）。
- 全量：`./scripts/test-postgres.sh` 迁移升降级 + alembic check + 全量 **2413 项通过、10 跳过（基线）、0 失败**（日志 `/tmp/beework-t412-pg.log`，Ran 2413 tests in 768.475s / OK，`No new upgrade operations detected`）。
- 合并部署：分支 `task/T-204-portal-entry-filter`（`f4f612d` 断言 + `d2bc89d` 文档）经 `integration/T-204-marketplace-catalog`（`833bb31`）fast-forward 合入 main 并推送；常驻栈已用同一部署管线重建，api/web/worker 健康启用，部署后实测 xiaozhi 员工 app-library 三项含 DevAuto（与停用前一致）。
- 常驻实测（xiaozhi `969f06ff-53f3-4925-8c68-1ee1c80596bf`，员工 `employee.demo@example.com`）：
  - 启用（row_version 1）：app-library 返回 3 项含 DevAuto（mode=devauto），能力卡片含 `devauto`，`/portal/me/devauto` 200。
  - 平台管理员 `PUT /app-management/devauto {"enabled":false,"row_version":1}` → 200（row_version 2）：app-library 只剩 2 个聊天应用、能力卡片无 `devauto`、`/portal/me/devauto` 404。
  - 重新启用（row_version 2 → 3）：三项入口全部恢复。
  - 截图（`.local/portal-entry-filter/`）：`412-portal-apps-enabled.png` / `412-portal-apps-disabled.png`（AI 应用库对照）、`412-portal-home-enabled.png` / `412-portal-home-disabled.png`（门户首页）。
- 跨租户与越权路径沿用既有测试覆盖（他租户员工 library 为空、`/portal/me/devauto` 404、跨租户头 404、viewer 403）。
- 环境修复随任务 411 部署完成：常驻 api 容器恢复 `DEVAUTO_TENANT_ID` / `DEVAUTO_SNAPSHOT_URL` 与 devauto 网络（此前 333 部署丢失，导致所有租户 DevAuto 入口被隐藏）。

### 第 2 轮

- 阶段：Codex 续做验收（派单 339）。
- 执行者：Codex（GPT-6）。
- 日期：2026-12-16。
- 结论：不通过。业务入口过滤符合预期，回归用例返修。
- Findings：
  - 339-01（中）`backend/tests/test_portal_main.py`。应用库条目 ID 是挂载 UUID，停用断言比较字面值 `devauto`。即使停用后仍返回 DevAuto，旧断言也会通过。能力卡片的固定 ID 与应用库挂载 UUID 是两个不同字段约定。

### 第 3 轮

- 阶段：返修。
- 执行者：Codex（GPT-6）。
- 日期：2026-12-16。
- 结论：339-01 已修复，转待复验。
- 记录：`backend/tests/test_portal_main.py` 在启用、停用两种状态下确认应用库 HTTP 200，并用条目 `mode` 验证 DevAuto 出现或消失。接口、过滤逻辑和迁移沿用现有部署。

### 第 4 轮

- 阶段：常驻复验。
- 执行者：Codex（GPT-6）。
- 日期：2026-12-16。
- 结论：通过。339-01 已修复，复验未发现新问题。按本次派单顺序转待合入。
- Findings：无。
- 记录：常驻环境使用小智科技平台管理员和员工会话实测。启用时能力卡片和 AI 应用库各 3 项并显示 DevAuto，数据接口 200。停用时两处各 2 项，DevAuto 消失，深链数据接口 404。随后恢复原启用状态，三处均恢复，挂载版本由 3 递进至 5。测试会话均已退出。浏览器证据四张存于 `.local/codex-338-340/339-*.png`。
- 检查两次写操作各生成平台审计与租户审计。修正后的单项用例通过；在独立测试进程里让应用库错误返回已停用的 DevAuto，确认该断言能捕获泄漏。
