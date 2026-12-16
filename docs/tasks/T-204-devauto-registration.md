# T-204/DevAuto 租户应用注册

前置为 T-204/BC-02-A 和 T-204/BC-02-C，均已完成。沿用应用注册框架的平台注册、租户挂载及审计约定。

## 范围与验收

- 平台管理员在「租户管理 → 租户详情 → 应用管理」看到 DevAuto 和当前租户的启用状态。
- 首次点击启用时，以 `devauto` 为应用标识注册 DevAuto，并在同一事务中启用当前租户。后续启用复用既有注册条目。刷新后回读真实状态。
- 参照 ToA 处理停用确认、下线、版本冲突和不可写租户。校验平台权限、CSRF、租户边界及双侧审计。
- 范围为 BeeWork 平台侧应用注册与租户挂载。DevAuto 服务接入、企业侧业务页面和任务执行另行定义。

## 完成情况

### 第 1 轮

- 阶段：开发与部署
- 执行者：Codex（GPT-6）
- 日期：2026-12-15
- 结论：开发与部署完成，待验收。
- 记录：从 `main@7c2dce2` 开发。常驻 API 和 Web 部署提交为 `15d62bb`，基于原运行版本 `628140a`。沿用原有服务配置与数据卷。

### 第 2 轮

- 阶段：Code Review 自审
- 执行者：Codex（GPT-6）
- 日期：2026-12-15
- 结论：通过
- 记录：看板维持待验收。核对了平台权限和 CSRF、先锁应用后锁租户、首启冲突回退、失败事务回滚、作用域与双侧审计。与 ToA 共用挂载事务，机构绑定仍仅在 ToA 路径执行。
- Findings：无。

## 完成记录

- 改动：`api/app_management.py`、`schemas/app_management.py`、`tests/test_app_management.py`、`tests/test_postgres_integration.py`、平台租户详情、应用挂载卡片及中英文文案。
- 接口：新增平台管理员专用 `GET /api/v1/platform/tenants/{tenant_id}/app-management/devauto` 和同路径 `PUT`。沿用 `registered_apps` 与 `app_mounts`，无新增迁移。
- 验证：`docker compose up -d --no-recreate --no-deps postgres valkey litellm mailpit`、Ruff 0.14.0、`./scripts/test-postgres.sh`、`npx tsc -b`、Lint、Build、i18n、renderer、Web 测试和 `git diff --check`。PostgreSQL 迁移升级、schema 检查、降级和重升通过；全量 2,423 项通过，0 失败，0 跳过（662.800 秒）；Web 35 项通过。独立测试库已清理。首轮全量暴露旧并发测试仍引用 ToA 私有函数，更新测试后两项并发专项和全量复跑通过。
- Chrome：独立环境验证键盘首启、刷新回读、停用取消与确认、焦点恢复、加载和失败重试。中英两种语言检查 1440、768、390 和 720 CSS px（200% 缩放等效布局）。同租户两次并发首启返回 200 和 409，版本为 1。PostgreSQL 并发测试分别验证 ToA 和 DevAuto 在两个租户同时首启时共用一条注册并各自挂载。常驻 Chrome 复核 [xiaozhi 应用管理页](http://127.0.0.1:5173/platform/tenants/969f06ff-53f3-4925-8c68-1ee1c80596bf?tab=app-management)。
- 第三方：注册与启停仅写入 BeeWork，未连接 DevAuto 执行服务。常驻 ToA 健康和原租户绑定状态已回读。
- 遗留：保留 10 条基线 Lint 警告、Vite 包体积提醒；`style:check` 报告原有 `App.css` 五处固定字号。
