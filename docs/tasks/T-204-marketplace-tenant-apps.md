# T-204 / 租户页已装应用统一管理（派单 338 → 任务 411）

**状态**：待验收（2026-12-16 开发完成）。

## 派单范围

- 平台租户详情「应用管理」页签只保留已装应用统一列表（ToA + DevAuto），提供状态、启停、绑定、指标/配置与控制台入口。
- 删除 DevAuto 单独卡片；租户页不再出现应用市场目录入口。
- 前置：应用市场目录补全（[T-204/目录补全](./T-204-marketplace-catalog.md)，派单 333）已完成并部署。
- 验收后合并、部署并附租户页改造前后对比截图。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Claude（GLM，后台派单代理）
- 日期：2026-12-16
- 结论：开发验证通过，转待验收。
- 记录：前一轮（派单 338）开发中途因主机离线中断，改动留在 `/Users/dev/AI/BeeWork-t411` 工作区未提交；本轮接续完成并验证。接口、模型与迁移均无变更。

### 完成记录

- 改动：新增 `frontend/src/pages/app-management/TenantInstalledApps.tsx`——ToA 与 DevAuto 统一已装列表：加载与错误重载、未注册/离线提示、启用/停用（停用需确认弹窗）、ToA 机构绑定状态与重试绑定、DevAuto 控制台入口、`row_version` 乐观并发；`TenantDetailPage.tsx` 应用管理页签移除市场目录链接与独立 DevAuto 挂载面板，改用统一列表（`canEnable` 沿用租户状态 trial/active/grace 判断）。
- 中英文文本（`settings.json` 各 +3）与 `app-management.css` 列表样式。
- 前端测试：`tests/tenant-billing.test.mjs` 新增 5 条——统一列表不含市场目录链接；启用应用的配置/指标与控制台深链；DevAuto 启停携带 `row_version` 且停用经确认弹窗；ToA 重试绑定发送 `retry_binding` 标记；未注册应用只显示注册提示且无操作按钮。接续时补齐测试桩缺失的 `devautoMount` 夹具，并让 PUT mock 回显写入后的状态（原桩回显旧状态导致 2 条用例失败）。
- Lint 保持基线 10 条警告：新增组件曾引入 2 条新警告（effect 内同步 setState、exhaustive-deps），已重构消除（重置改到重载按钮事件、错误消息延后到渲染时翻译）。
- 启停、租户锁、`row_version` 校验与审计沿用已验收的 `/api/v1/platform/tenants/{tenant_id}/app-management/{app}` GET/PUT 实现，本轮未改动。

## 验证（2026-12-16）

- 四件套：Compose up -d 通过；Ruff 0.14.0 `check .` 全部通过；`./scripts/test-postgres.sh` 独立库迁移升降级 + alembic check + 全量 2431 项通过（0 失败，日志 `/tmp/beework-t411-pg.log`，Ran 2431 tests in 795.778s / OK）；web 容器 `npx tsc -b`、`npm run lint`（10 条警告为基线）、`npm run build` 通过。
- 前端 `npm test`：tests 31/31、portal-chat 12/12、组件渲染检查通过；`npm run i18n:check` 31 命名空间通过。
- 截图：租户页改造前后对比见 `.local/marketplace-tenant-apps/`。
