# T-214 平台租户页界面优化

**依赖**：T-100（已完成）　**PRD**：3.12.2、3.12.5、3.12.6，演进 PRD 13.3

## 范围与验收

- 租户目录顶部展示服务端计数，保留排序、分页及现有操作。状态与操作同列，空目录引导新建，读取失败支持重试。
- 详情概览先展示用量和健康指标，企业、管理员、套餐及部署信息使用紧凑卡片。状态与可用操作放在同一行，生命周期确认沿用服务端状态与复核约束。
- 开通、编辑及详情展示已知枚举的本地化文案。租户页面显示实际工作区标识，清理旧域名文案。
- 按前端设计规范及完成检查验证。范围限平台租户 UI，不涉及域名路由、租户 API 或数据迁移。

## 完成记录

- 目录 `PlatformTenantsPage.tsx` 顶部展示服务端总数及各状态计数。列表内状态、编辑和生命周期入口同列，保留分页、排序及待复核区。空目录可创建租户，空分页可回第一页，读取失败可重试。
- 详情 `TenantDetailPage.tsx` 将点数、控制台及门户席位、7 天错误率和续费风险放在概览顶部，四组资料改用紧凑卡片。`TenantLifecycleDialog.tsx` 统一目录和详情的确认流程、键盘焦点、待提交及失败状态。
- `TenantCreateWizard.tsx`、`TenantEditPage.tsx`、`TenantProvisioningProgress.tsx`、`TenantContactsPanel.tsx` 和中英 `platform.json` 清理旧域名与枚举显示。域名文案改为显示工作区标识。新增 `tenant-management.css` 使用现有样式令牌。
- 接口和迁移均为 0。沿用平台租户目录、详情、行业字典、生命周期及审计接口。本次没有调用真实第三方引擎。
- 前端 `npm test` 通过 29 项节点测试及组件渲染检查。`npm run test:portal-main`、`npm run i18n:check`、Compose Web 容器内的 `npx tsc -b && npm run lint && npm run build` 及 `git diff --check` 通过。
- Chrome 用受控 API 响应检查 1440、768、390px 及 200% 等效视口中的中英文页面、长名称、横向滚动边界、主要状态和确认流程。覆盖空目录及新建入口、读取失败及重试、403、已删除租户、确认焦点回退、必填原因、提交中防重和成功后状态刷新。
- 样式检查例外待验收确认。原有 `App.css` 的 5 处固定字号仍使 `npm run style:check` 失败，本次页面样式使用 `--fs-*` 令牌。保留前端原有 10 条 Lint 警告及 Vite 包体警告。浏览器未对生产租户或真实外部服务执行写入。
- 真实本地 API 冒烟通过。Chrome 使用独立 PostgreSQL 验证平台登录、目录统计、详情指标、正式 → 宽限、页面刷新后的持久化、回款恢复、停用复核请求、重复申请 409 及审计历史。发起人能看到待他人复核，租户在复核前保持正式。临时 API 和浏览器测试库已清理。
- Compose 依赖启动通过。Ruff 0.14.0 通过。独立测试库执行 `./scripts/test-postgres.sh`，迁移升级、模型一致性、降级及再升级通过，2,413 项通过，0 失败、0 跳过。临时全量测试库已清理。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex / GPT-6
- 日期：2026-12-15
- 结论：实现和验证完成，待验收。
- 记录：前端、浏览器和 PostgreSQL 验证见完成记录。全局样式检查的既有例外待验收确认。

### 第 2 轮

- 阶段：Code Review（自审）
- 执行者：Codex / GPT-6
- 日期：2026-12-15
- 结论：通过，待验收。
- Findings：
  - 本次改动无 findings。
- 记录：核对目录加载与分页、详情指标数据源、旧域名清理、双语文案以及生命周期请求和复核约束。全局样式检查例外见完成记录。

### 第 3 轮

- 阶段：验收（派单 268）
- 执行者：Codex / GPT-6，辅助审查 GitHub Copilot CLI 1.0.125 / mai-code-2-flash
- 日期：2026-12-15
- 结论：**不通过，转返修中。** 送验提交 `f981241`。确认高危 0、中危 4、低危 0。T214-01 对应规格明确要求，修正后复验。
- Findings：
  - [T214-01] 严重度：中。涉及文件：`frontend/src/pages/platform/TenantCreateWizard.tsx:588,602,761`、`frontend/src/pages/platform/TenantEditPage.tsx:41,282`、`frontend/src/i18n/{en,zh-CN}/platform.json:516-517,555`。详情显示工作区标识，开通和编辑表单仍将同一字段标为“子域名 / Subdomain”，开通可用性和摘要也沿用旧称。标识冲突时，现有 `backend/src/zhideck/api/tenant_profiles.py:50` 返回的“该子域名已被占用”也会原样显示。Chrome 在编辑部署分区复现了中英文标签。需统一字段、可用性和摘要文案以满足验收。
  - [T214-02] 严重度：中。涉及文件：`frontend/src/pages/platform/PlatformTenantsPage.tsx:249-251,294-313`。切到英文后，待复核区标题、表头、操作提示和截止时间仍使用中文或中文区域格式。Chrome 已复现英文页标题与中文待复核区同屏。
  - [T214-03] 严重度：中。涉及文件：`frontend/src/pages/platform/PlatformTenantsPage.tsx:209-216,239-251,389-394`。写入成功后，任一刷新请求失败会使其他成功响应被丢弃。生命周期提交仅更新租户行，可能保留陈旧计数和复核队列。复核提交成功后，界面可能继续显示已处理的请求。
  - [T214-04] 严重度：中。涉及文件：`frontend/src/pages/platform/PlatformTenantsPage.tsx:113-141`。目录、统计、待复核、行业与套餐共用一次聚合读取。Chrome 对统计请求注入 503 后，正常的目录数据被隐藏，恢复该请求后点击重试可恢复目录。
- 高危初审复核：Copilot 初审将默认关闭双人复核列为高危。送验差异未触及后端，基线 `backend/src/zhideck/config.py:18-20` 和开发状态已记录 2026-11-09 的产品决定。任务要求沿用服务端约束。开启 `TENANT_LIFECYCLE_REVIEW=true` 后，真实本地 API 验证停用进入待复核且租户仍为正式，重复申请返回 409。Copilot 二次审查撤回高危。T214-02 的硬编码及 T214-03、T214-04 的聚合请求在基线已存在，送验版本仍可触发。PRD 的 24 字符限额适用于从名称自动生成，创建向导已实现该截断，复审提出的手工输入长度疑问未计入 findings。
- 记录：真实本地 Chrome 回归通过平台登录、目录计数、详情指标、正式与宽限之间的转换和刷新持久化、停用待复核及审计历史。中英文目录和详情在 1440、768、390px 与 200% 等效布局（720 CSS px）下通过溢出检查，Escape 关闭后焦点回到触发按钮。前端 29 项测试、组件渲染、门户路由、i18n、宿主及 Linux 容器的类型检查、Lint 和构建、Ruff 0.14.0 均通过。保留 10 条 Lint 与 Vite 体积警告。`style:check` 复现未改动的 `App.css` 5 处固定字号，例外仍待开发负责人确认。本轮无第三方引擎调用。
- PostgreSQL 复跑：`TEST_DB_NAME=beework_test_t214_accept_268 ./scripts/test-postgres.sh`。迁移升级、模型一致性检查、降级及再次升级通过，全量 2,413/2,413 通过，0 失败、0 跳过（745.847 秒）。浏览器与全量测试使用不同的临时 PostgreSQL 库，均已清理。
### 第 4 轮

- 阶段：返修（派单 268 返修续，job 277）
- 执行者：Claude Code
- 日期：2026-12-15
- 结论：第 3 轮 4 条中危 findings 全部修复，待复验。
- Findings：
  - 本次返修无新增 findings。
- 修复：
  - [T214-01] 开通向导与编辑页的字段标签、可用性提示及实时摘要统一改为「工作区标识」：中英 `platform.json` 的 `tenantCompletion.subdomain`、`subdomainAvailable`、`subdomainRequired`。后端占用提示 `backend/src/zhideck/api/tenant_profiles.py` 与保留名提示 `backend/src/zhideck/tenant_identifiers.py` 同步改为「该工作区标识已被占用 / 为平台保留名称」。无接口与迁移变更。
  - [T214-02] 待复核区标题、约束说明、表头、等待文案、通过/驳回按钮及复核结果提示全部改用 `tenantUi.review*` 等 14 个新增键（中英对照）；截止时间改用 `currentLocale()` 本地化格式，不再写死 `zh-CN`。
  - [T214-03] `refresh()` 改为 `Promise.allSettled`：成功响应逐项落地并返回首个失败消息；复核提交成功后即使刷新部分失败仍显示成功提示并单独展示刷新失败；生命周期保存后的刷新同样只对失败部分报错，不再丢弃已成功的响应。
  - [T214-04] 目录聚合加载改为 `Promise.allSettled`：仅目录请求失败才进入目录失败态；统计、待复核、行业与套餐请求失败降级为页面错误提示且不影响目录展示。
- 验证：前端 `npm test` 29/29 通过，`npm run test:portal-main` 与 `npm run i18n:check`（31 个命名空间）通过；Web 容器内 `npx tsc -b`、`npm run lint`（0 错误，保留原有 10 条警告）与 `npm run build` 通过；Ruff 0.14.0 通过；`git diff --check` 干净。
- PostgreSQL 复跑：`./scripts/test-postgres.sh` 使用一次性测试库，迁移升级、模型一致性、降级及再升级通过，全量 2,413/2,413 通过，0 失败（812.972 秒）。本轮无第三方引擎调用，无浏览器写入真实服务。

### 第 5 轮

- 阶段：复验（派单 268 返修续，job 277）
- 执行者：GitHub Copilot CLI 1.0.125（只读复核），复验驱动 Claude Code
- 日期：2026-12-15
- 结论：**复验通过，转已完成。** 返修提交 `61bdbdf`（diff `e248aaf..61bdbdf`，共 8 个文件）。第 3 轮 4 条中危逐条核对均已修复，高危 0 项，新 Findings：空。
- 复验明细：
  - [T214-01] 已修复：中英 `platform.json` 与后端 `tenant_profiles.py`、`tenant_identifiers.py` 文案统一为「工作区标识」，全仓无 UI 文案残留「子域名」（`TenantCreateWizard.tsx:88` 为识别旧错误文本的正则，非展示文案）。
  - [T214-02] 已修复：待复核区标题、约束、表头、等待文案、按钮与结果提示的 14 个新增键中英齐全，截止时间用 `currentLocale()` 本地化格式。
  - [T214-03] 已修复：`refresh()` 改 `Promise.allSettled`，成功响应逐项落地并返回首个失败消息，复核与生命周期写成功不被刷新失败丢弃。
  - [T214-04] 已修复：目录聚合逐请求降级，仅目录失败进入失败态，统计/待复核/行业/套餐失败降级为页面提示。
- 记录：Copilot CLI 复跑 `npx tsc -b` 无报错；返修未触及接口与迁移，未引入新问题。未重跑 lint/build 与后端测试（第 4 轮返修已通过前端 29 项、i18n:check 31 个命名空间、容器 tsc/lint/build、Ruff 0.14.0 与 PostgreSQL 全量 2,413 项）。
