# T-006a 三环境入口简化

**依赖** T-006、T-024（已完成）。依据派单 267 的[三环境评估](https://github.com/zhip85/ZhiDeck/blob/d75da5f4cfdc165f941bb13e72c6334f32613601/docs/tasks/tenant-environment-app-registration-assessment.zh-CN.md#一租户三环境)、原 PRD GLB-021、GLB-087、SET-040、RUL-004 与演进 PRD §24.4。267 更新顶栏入口及控制台环境筛选的范围。

## 范围及验收

- 顶栏移除全局环境切换及轮询。常规操作以生产为默认。既有草稿、试跑、审批发布和回滚继续沿用各自入口。
- 模型设置提供按套餐可用的环境入口。渠道、API Key 保留环境选择和实际环境标识。
- 仪表盘、报表、智能体指标和实时会话保留页面内环境筛选。报表支持已有环境查询链接。企业与生产单环境租户分别验证。
- 保留服务端三环境标识、API、客户权益和存量数据。保持 T-013 阻塞。应用注册、环境收敛、数据迁移和新发布规则均在本任务范围之外。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex / GPT-6
- 日期：2026-12-15
- 结论：通过，转待验收。
- 记录：按 267 交付生产默认的环境入口，保留企业租户三环境操作与历史查询。PostgreSQL 全量 2,413 项、前端 29 项及真实本地网关验证通过。

### 第 2 轮

- 阶段：Code Review（自审）
- 执行者：Codex / GPT-6
- 日期：2026-12-15
- 结论：通过
- 记录：待验收。检查环境变化时旧结果清理、报告链接、租户权益、未保存表单及导航响应式布局。
- Findings：空。基线样式检查问题见遗留问题。

## 完成记录

### 改动文件

- 控制台外壳和请求客户端（`App.tsx`、`api.ts`）删除顶栏环境状态及隐式请求头。移除原轮询组件，新增通用页面控件 `components/EnvironmentFilter.tsx`。
- 页面文件为 `Dashboard.tsx`、`DashboardFilters.tsx`、`AssistantPerformanceReport.tsx`、`AssistantDashboardMetrics.tsx`、`AssistantDetailPage.tsx`、`LiveConversationsPage.tsx`。仪表盘、报告、智能体指标及实时会话通过页面筛选发送环境查询参数。切换时清理旧环境结果，保留同页的其他筛选项。报表链接保留环境参数，并按租户可用环境解析。
- `TenantModelSettingsPage.tsx` 使用生产默认值、按配置响应及成员身份提供环境选择，并保护未保存改动。渠道与 API Key 沿用其环境字段。`AssistantBasicsPanel.tsx` 提示 AI 建议使用生产模型和用量。
- `App.css` 维护相关页面窄屏布局、控件边界、焦点指示。中英文词条与 `browser-boundaries.test.mjs` 随入口调整更新。任务看板、开发状态及工程约定更新。
- 后端只更新 `current_environment` 的说明。无数据迁移、新增接口或新写操作。保留三环境权益及 API 约定、渠道和凭证绑定、网关隔离、历史数据与审计。T-013 继续阻塞。

### 验证

- 隔离工作树使用本地 Compose 独立项目，`docker compose up -d` 通过。后端 Ruff 0.14.0 全量检查通过。
- Compose 内前端 `npx tsc -b`、`npm run lint`、`npm run build`、`npm run i18n:check` 通过。`npm test` 通过 29 项（20 项浏览器边界及 9 项门户聊天）和组件渲染检查。为容器挂载仓库测试夹具后，`npm run test:portal-main` 通过。
- Chrome 接真实本地 API 和 PostgreSQL，验证企业版与生产单环境租户、忽略旧全局环境偏好、默认生产、查询不串环境、报表深链及导出可用、模型改动确认及取消、实时会话空状态和失败重试、渠道与凭证的环境选项、旧请求头及 403 权益校验。
- Chrome 验证 1440、768、390 CSS 像素及 1440 像素下 200% 的等效布局；检查英文、键盘聚焦与 Escape 后焦点返回。控件文字、边界和焦点颜色在白底与画布背景上达到相应对比度。
- `check_gateway_e2e.py` 经真实本地 LiteLLM 通过，覆盖模型同步、虚拟 Key 权限、租户停用与恢复。独立验证栈开启已有的双人复核选项，使用脚本支持的公开占位端点进行网关权限检查。未调用外部模型供应商、Dify 或 Langfuse。

### 遗留问题

- `npm run style:check` 报告 `App.css` 的 5 处既有固定字号。已用 main 同一脚本复现，代码内容一致。Lint 10 条既有警告与 Vite 包体积警告仍在。

### 第 3 轮

- 阶段：验收（派单 271）
- 执行者：GitHub Copilot CLI 1.0.125（只读复核），验收驱动 Claude Code
- 日期：2026-12-15
- 结论：**通过，转已完成。** 送验提交 `523a545`。高危 0、中危 0、低危 0，Findings：空。
- Findings：空。
- 记录：Copilot CLI 只读复核 `git diff a0866b1...HEAD` 全部改动并逐条对照「范围及验收」：顶栏环境切换、轮询与隐式 `X-Environment` 头已移除，默认生产；仪表盘、报表、智能体指标、实时会话改用页面内 `EnvironmentFilter` 并在切换时清理旧结果；报表旧链接按 `tenant.environments` 解析并回落生产；模型设置环境选择带未保存改动确认保护；渠道/API Key 沿用环境字段；企业租户三环境保留；无新增接口、迁移或写操作；中英文案同步；权限、租户隔离与审计链路未受影响。本轮为静态审查，未重跑测试套件（开发与自审轮已完成 PostgreSQL 全量 2,413 项、前端 29 项及真实网关验证）。
