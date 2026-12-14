# T-211 前端测试补强与安全审计

**依据**：开发负责人直接派单。PRD NFR-008 / NFR-009，演进 PRD 5.4、12.4、18.4。沿用 T-126 安全门禁。开发基线为 `main` 的 `c956010`。

## 范围与验收

- 使用现有前端工具链补齐边界回归，并在 CI 执行新用例和既有专项检查。
- 静态核对浏览器端认证状态、请求边界、内容渲染与生产安全头，运行依赖审计与仓库安全基线检查。
- 在 `.result` 记录新增用例数、验证结果及高危项。登录、权限和数据隔离沿用服务端产品规则。

## 完成记录

- 变更文件：`frontend/tests/browser-boundaries.test.mjs`、`frontend/package.json`、`.github/workflows/ci.yml`、任务与进度记录、`.result`。沿用 Node.js 测试运行器、jsdom 和 Vite。无新增依赖、迁移、接口或第三方引擎联调。
- 自动化：新增 20 条命名用例，覆盖 CSRF Cookie 新旧兼容、读写请求头、后台请求、401/403/404、204、自定义域名并发查询与存储迁移。已有 9 条门户聊天用例、组件安全渲染和门户路由／卡片专项均接入 CI。
- 审计范围：`frontend/src/api.ts`、浏览器存储、组件和门户渲染、对外链接及 Widget 数据输出。核对服务端在写入时验证 CSRF 和来源，在租户及门户场景校验成员、资源范围及席位。生产部署声明 Secure 会话 Cookie，服务端会话 Cookie 同时使用 HttpOnly、SameSite=Strict。
- 生产响应：重新构建 Web 镜像，在本地验证首页和门户深链返回 CSP、禁止嵌入、禁止 MIME 嗅探、无 Referrer、COOP 和 Permissions Policy，缺失的 JavaScript 资源返回 404 且包含 nosniff。HSTS 检查覆盖 Caddy 配置与离线门禁。
- 应用审计发现：应用源码抽查未确认高危或严重项。低危 [FE-01] 涉及 `frontend/src/api.ts` 的请求地址边界。通用请求助手按请求方法附加自定义头，未验证参数属于同源 API。当前审查的调用使用站内 API，生产 CSP 限制连接来源，作为后续防御加固项记录。[Fetch credentials 行为](https://developer.mozilla.org/en-US/docs/Web/API/Request/credentials)
- 镜像审计发现：高危 [FE-02] 涉及 `frontend/Dockerfile.prod` 和 `frontend/nginx.prod.conf`。使用当前 Dockerfile 重建后，`nginx -v` 报 NGINX 1.27.5，`/etc/alpine-release` 为 3.21.10。Alpine 3.21 的常规支持于 2026-11-01 结束。Trivy 0.77.0 的软件包扫描返回 0 项，同时标记 Alpine 3.21 已结束支持，提示扫描可能漏报。NGINX 版本落入厂商已公布的 CVE-2026-123007、CVE-2026-123633 等受影响区间，前两项按 CERT-EU 为 CVSS 8.1。容器的 `nginx -T` 显示 Web 站点在 8080 监听明文 HTTP，未配置 NGINX HTTP/2 或上游代理。该核对只确认当前配置和版本范围，实际生产配置暴露情况未测试。发布镜像应升级到仍受支持的 Alpine 分支及包含厂商修复的 NGINX 版本，再重建、复扫并验证响应头。[NGINX 公告](https://nginx.org/en/security_advisories.html) · [CERT-EU 通告](https://cert.europa.eu/publications/security-advisories/2026-022/) · [Alpine 支持周期](https://alpinelinux.org/releases/)
- 本次使用本地容器、jsdom、测试数据库和静态复核。生产域名、外部渗透测试和第三方业务引擎联调留待各自的验收流程。
- 验证命令：`npm ci`、`npm test`、`npm run test:portal-main`、`npx tsc -b`、`npm run lint`、`npm run i18n:check`、`npm run build`、`npm audit --json`、`python3 ../scripts/check_npm_audit.py` 及 `python3 scripts/check_security_baseline.py` 均通过。Linux 容器中复跑类型、Lint、国际化、前端回归和构建通过，Lint 有 10 条既有警告，构建有大包警告。
- 验证命令：Ruff 0.14.0 后端检查通过，`./scripts/test-postgres.sh` 在专项数据库完成迁移升降级与结构检查，全量 **2,413 通过、0 失败、0 跳过**。复用了已运行的 Compose 依赖。
- 验证命令：`docker build --file frontend/Dockerfile.prod frontend`、`nginx -T`、本地 HTTP 响应头检查、Trivy 0.77.0 源码密钥与生产镜像扫描已运行。高危部署风险 FE-02 作为审计发现待处置。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex / GPT-6
- 日期：2026-12-14
- 结论：前端测试补强与安全审计完成，进入自审。
- 记录：新增前端回归 20 条，接入 CI，完成本地检查与发布镜像审计。用例数和高危项已写入 `.result`。

### 第 2 轮

- 阶段：Code Review（自审）
- 执行者：Codex / GPT-6
- 日期：2026-12-14
- 结论：通过。本次测试与审计交付待验收，生产镜像风险仍待处置。
- 记录：自审核对测试隔离、CI 执行入口和审计归类。审计 findings 为完成记录中的 FE-01（低，`frontend/src/api.ts`）和 FE-02（高，`frontend/Dockerfile.prod`、`frontend/nginx.prod.conf`）。

### 第 3 轮

- 阶段：验收
- 执行者：Codex / GPT-6
- 日期：2026-12-14
- 结论：通过，转已完成。
- 记录：合并候选树的 PostgreSQL 迁移升级、schema 检查、降级、再升级均通过。后端全量 2,413/2,413 通过，0 失败、0 跳过。Ruff 0.14.0、Web 类型检查、Lint、国际化与构建通过。前端新增的浏览器边界回归 20/20、门户聊天 9/9、组件渲染和门户路由／卡片两项专项全部通过。npm 审计 0 项，仓库离线安全基线通过。重建生产 Web 镜像并核对首页、门户深链和缺失静态资源的响应，3/3 通过。未涉及模型、网关或第三方业务引擎联调。
- [FE-01] 严重度：低。涉及文件：`frontend/src/api.ts`。通用请求助手缺少显式同源地址校验，调用者传入外部地址时会附加请求上下文。现有审查覆盖站内调用，生产 CSP 限制连接目的地。保留为既有审计项。
- [FE-02] 严重度：高。涉及文件：`frontend/Dockerfile.prod`、`frontend/nginx.prod.conf`。重建后仍为 NGINX 1.27.5 / Alpine 3.21.10，NGINX 版本落入厂商公布的受影响范围，Alpine 3.21 已结束常规支持。静态站配置未启用 NGINX HTTP/2。生产镜像升级和复扫留待发布跟进。本任务的交付范围为测试补强和风险登记。[NGINX 公告](https://nginx.org/en/security_advisories.html) · [Alpine 支持周期](https://alpinelinux.org/releases/)
