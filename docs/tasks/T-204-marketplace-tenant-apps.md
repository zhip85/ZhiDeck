# T-204 / 租户页已装应用统一管理（派单 338 → 任务 411）

**状态**：阻塞，待确认平台页到租户业务入口的访问规则。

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

## 完成情况（续）

### 第 2 轮

- 阶段：合并部署收尾（派单 340 接续）
- 执行者：Claude Code（派单 340，GLM）
- 日期：2026-12-16
- 结论：已合并 main 并完成常驻部署验证，转待验收（代码合入在前、看板验收随负责人复审）。
- 记录：
  - 回填第 1 轮 `{PGTOTAL}` 占位为实测 2431（0 失败）。
  - 提交 `eccbb24` 推送 `origin/task/T-204-marketplace-tenant-apps`，经 `integration/T-204-marketplace-catalog`（`807fece`）fast-forward 合入 main 并推送。
  - 合并前复验：Ruff 0.14.0 全过（ruff 0.14.0 容器镜像实跑）；web 容器 `tsc -b`、`lint`（10 条基线警告）、`build`、`npm test`（31/31 + 12/12 + 渲染检查）、`i18n:check`（31 命名空间）全部通过；宿主机 `test:portal-main` 通过（容器内因只挂载 frontend 目录缺 `../backend` fixture，属环境限制，CI checkout 布局下可用）。
  - 常驻部署：从容器运行时环境快照重建 `.local/t411-deploy.env`（BW_MARKET_DEPLOY_* 69 项 + DEVAUTO_* 5 项），`compose.yaml + marketplace-catalog-resident.compose.json + compose.devauto.yaml` 校验通过后 `up -d`。**修复了 333 部署丢失的 api 容器 `DEVAUTO_TENANT_ID` / `DEVAUTO_SNAPSHOT_URL`**，worker 已重启读取新源码。
  - 常驻实测（xiaozhi `969f06ff` 租户详情 → 应用管理页签）：统一已装列表显示 ToA 应用（已启用、机构已绑定，停用/配置与指标入口）与 DevAuto 应用（已启用，停用/打开派单控制台入口）；无市场目录入口、无独立 DevAuto 卡片。中英文截图：`.local/marketplace-tenant-apps/411-tenant-apps-unified.png`、`411-tenant-apps-unified-en.png`、`411-tenant-apps-after.png`（租户列表）。
  - 迁移仍为 `0109_marketplace_resident`，无新增迁移。

### 第 3 轮

- 阶段：Codex 续做验收（派单 338）。
- 执行者：Codex（GPT-6）。
- 日期：2026-12-16。
- 结论：不通过。统一列表和实际挂载状态通过，业务入口阻塞。
- Findings：
  - 338-01（中）`frontend/src/pages/app-management/TenantInstalledApps.tsx`、`frontend/src/App.tsx`。ToA「配置与指标」跳到租户侧 `/app-management/toa`。常驻平台管理员没有租户成员身份，导航回到平台总览；既有 T-204/BC-02-C 将机构数据限制在 L2 的 `toa:view`。
  - 338-02（中）`frontend/src/pages/app-management/TenantInstalledApps.tsx`、`frontend/src/App.tsx`、`backend/src/zhideck/api/devauto.py`。DevAuto「打开派单控制台」跳到员工门户 `/portal/devauto`。常驻平台管理员被送回平台总览；数据接口同时限制租户角色、席位和绑定实例，并拒绝平台身份。
- 记录：使用 Chromium 在 1440×900 对比合并前提交 `88836fd` 的前端和常驻 `7578e30`。使用同一常驻 API 读取小智科技。统一列表显示已启用、机构已绑定的 ToA 及已启用的 DevAuto。原市场目录入口与独立 DevAuto 卡片已移除。改造前后及重定向证据共四张，存于 `.local/codex-338-340/338-*.png`。

## 问题

338 要求平台租户详情提供 ToA 指标及 DevAuto 控制台入口。T-204/BC-02-C 将平台操作限定为挂载管理，T-204/321 将 DevAuto 派单数据限定在有授权与席位的租户用户。请确认平台页是否只提供挂载管理，由获授权的租户用户打开业务页，或补充平台管理员可查看的范围与授权条件。当前实现及权限边界等候确认。
