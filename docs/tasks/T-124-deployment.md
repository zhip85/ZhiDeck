# T-124 部署：Helm、单机与私有化开关

**版本**：V1.0（生产门禁）　**依赖**：T-120、T-121、T-123　**PRD**：NFR-018、PLT-020 子域名、3.14.1 白标与自定义域名、8.3#15（MCP stdio 私有化）

## 范围

1. Helm chart：api、worker、web、迁移 Job、Ingress（`*.beework.ai` 泛域名 + 每租户子域名路由、自定义域名证书）、HPA、PodDisruptionBudget、资源限制、Secret 引用（不在 values 中放明文）。第三方引擎按各自官方 chart 部署，本 chart 只配置地址与密钥。
2. 单机部署：`compose.prod.yaml`（与开发 compose 分开）、TLS（反向代理）、初始化脚本（创建平台管理员、平台默认数据）。
3. 私有化开关（NFR-018）：关闭多租户（单租户模式：隐藏平台后台的租户运营与计费，开通一个固定租户）、关闭计费、开启 MCP stdio（T-072 预留）、放开 LDAP/工具的内网地址策略（显式配置的网段白名单）。
4. 白标：自定义域名（加购）绑定、证书签发流程说明。
5. 部署文档 `docs/ops/deploy.md`。

## 验收标准

- [ ] 在 kind 或 k3d 集群上 `helm install` 后冒烟测试通过；单机 compose.prod 冒烟测试通过。
- [ ] 单租户模式下平台计费与租户列表接口返回 404。

## 进展记录（2026-11-18）

- 已完成无需服务器的单机部署首个切片：独立 `compose.prod.yaml`、静态前端镜像、Caddy 本地 / 正式域名 TLS 配置、一次性迁移与首个平台管理员初始化、生产密钥强校验、持久化数据卷、冒烟脚本和 `docs/ops/deploy.md`。
- 本机已从空数据卷实际构建并启动隔离的生产模拟栈，迁移、管理员初始化、API / Worker、静态前端、Caddy 内部 CA HTTPS 和健康检查通过。
- 待完成：Helm、单租户模式、计费开关、MCP stdio、内网白名单、自定义域名流程，以及真实服务器 / 正式域名验收。

## 完成情况

> 以下内容只追加、不得覆盖或删除以往轮次。阶段结束时由执行该阶段的 Agent 按第 1、2、3……轮追加记录，并同步更新看板状态。

### 第 1 轮

- 阶段：开发（继续首个 Codex 切片）
- 执行者：Agent（opencode / deepseek-v4.1-flash-free）
- 日期：2026-12-03
- 结论：开发完成，转待验收。代码、迁移、自动化测试、Helm 模板渲染、Caddy 配置校验通过；集群安装、真实 Compose 冒烟与正式域名证书仍需验收环境补做。

#### 改动文件

- 部署：`deploy/helm/beework/`（Chart、values、Deployment、迁移 Job、Service、Ingress、HPA、PDB、ServiceAccount、ConfigMap、NOTES）、`compose.prod.yaml`、`.env.prod.example`、`scripts/check_prod_compose.sh`、`config/caddy/Caddyfile.prod`、`docs/ops/deploy.md`。
- 后端开关与引导：`backend/src/beework/config.py`、`deployment.py`、`bootstrap_production.py`、`api/__init__.py`、`api/common.py`、`schemas/__init__.py`、`api/conventions.py`、`tools/http.py`。
- 白标：`models/custom_domains.py`、`models/__init__.py`、`schemas/custom_domains.py`、`api/custom_domains.py`、`entitlements.py`。
- MCP stdio：`models/capabilities.py`、`schemas/capabilities.py`、`tools/mcp_client.py`、`capability_service.py`、`api/capabilities.py`、`frontend/src/pages/capabilities/{McpFormPage.tsx,types.ts}`。
- 前端：`frontend/src/pages/settings/CustomDomainPage.tsx`、`SettingsTabs.tsx`、`App.tsx`、`frontend/src/types.ts`、`pages/platform/PlatformConsole.tsx`、中英文 `capabilities.json` / `platform.json` / `settings.json`。
- 测试：`backend/tests/test_deployment.py`、`test_custom_domains.py`、`test_mcp_stdio.py`、`test_conventions.py`。

#### 迁移与接口

- `0098_custom_domains`：新增 `tenant_custom_domains`（每租户最多一条，域名全局唯一），`down_revision=0097_run_confirmation`，可降级。
- `0099_mcp_stdio`：`mcp_connections` 新增 `command` / `args`，`down_revision=0098_custom_domains`，可降级。
- 新增 `/api/v1/tenant/custom-domain` GET / PUT / DELETE、`/verify` POST、`/api/v1/public/custom-domain/ask` GET。
- `CurrentUserResponse.deployment` 新增 `{multi_tenant, billing, mcp_stdio}`，用于前端隐藏不可用模块。
- 未改变既有对外契约；关闭模块时统一返回 404 `not_found`。

#### 验证命令与结果

- `uvx ruff@0.14.0 check .`：本机无 uvx，改用等价 `ruff:0.14.0` 容器，全部通过。
- `./scripts/test-postgres.sh`：迁移升级 / `alembic check` / 降级到 base / 再升级通过；全量 **2128 项通过**（含新增部署 404、单租户 bootstrap、自定义域名 11 项、stdio 10 项、内网白名单 1 项）。
- `helm lint deploy/helm/beework`：通过。
- `helm template`（默认与单租户 / 关计费 / 开 stdio / 内网白名单 / 自定义域名参数）：渲染 15 个资源，YAML 解析通过。
- `caddy validate --config config/caddy/Caddyfile.prod`（Caddy 2.8.4）：通过。
- 前端 `npx tsc -b && npm run lint && npm run build`：通过；`npm run i18n:check`、`npm run test:renderer` 通过；`style:check` 报 `App.css` 5 处既有 px 字号（非本次改动）。
- 真实第三方引擎：未新增或修改网关 / Dify / Langfuse 调用，未连真实供应商。

#### 遗留与验收待办

- 本机 Docker 凭据助手因 keychain 不可访问无法拉取基础镜像，`./scripts/check_prod_compose.sh` 本轮未重新跑通；首个切片已在 2026-11-18 从空数据卷验证过生产模拟栈。
- 本机无 kind / k3d，未执行 `helm install` 冒烟；需在有镜像仓库凭据的集群补验。
- 真实服务器、正式域名、真实 ACME 证书、自定义域名 DNS 与证书签发未验收。
- 设计规范：新设置页沿用既有 `settings-page` / `privacy-form` / `ConfirmDialog`，已覆盖加载、空、错误重试、保存中、无权限和删除确认状态；按 `docs/design-system.md` 应做的真实浏览器 1440 / 768 / 390 与 200% 缩放目视检查未执行。`style:check` 的 5 处 `App.css` px 字号为既有问题。

### 第 2 轮

- 阶段：Code Review
- 执行者：Agent（opencode / deepseek-v4.1-flash-free）
- 日期：2026-12-03
- 结论：**不通过**。本轮只做审查，未修改代码；以下 finding 为返修依据。开发自测与文档记录完整，但 Helm 默认安全上下文、MCP stdio 的权限边界、自定义域名的请求来源与租户解析存在会阻断验收的问题。

#### Findings

| 编号 | 严重度 | 涉及文件 | 问题与失效机制 |
|---|---|---|---|
| CR-01 | 高 | `deploy/helm/beework/values.yaml:175`、`deploy/helm/beework/templates/deployment-*.yaml`、`backend/Dockerfile`、`frontend/Dockerfile.prod` | Chart 默认给所有 Pod / 迁移 Job 设置 `runAsNonRoot: true`，但镜像没有非 root `USER`（`python:3.12-slim`、`nginx:1.27-alpine` 默认 root），也没有设置 `runAsUser`。kubelet 会以“image will run as root”拒绝启动，`helm install` 后 API / Worker / Web / migrate 全部无法拉起。这是默认值问题，不是用户漏配。 |
| CR-02 | 高 | `backend/src/beework/tools/mcp_client.py`、`backend/src/beework/capability_service.py`、`backend/src/beework/api/capabilities.py` | 私有化开启 stdio 后，拥有 `capabilities:edit` 的租户管理员可以提交任意命令。`StdioMcpClient` 用 `subprocess.Popen` 继承了 API / Worker 的完整环境变量与文件系统，包括 `DATABASE_URL`、`AUTH_SECRET`、`MODEL_CREDENTIALS_SECRET`、LiteLLM 密钥等；命令也可读取容器内文件。当前注释假设“能编辑 MCP 的人本就有 Worker 权限”，但实际是普通租户管理员获得了读取部署密钥的路径。应限制 stdio 为平台管理员能力，或使用隔离 runner / 最小化环境变量。 |
| CR-03 | 高 | `backend/src/beework/config.py:240`、`backend/src/beework/auth.py:79`、`backend/src/beework/api/custom_domains.py` | 自定义域名只做了绑定与证书 ask，没有接入租户解析；同时 `origin_allowed()` 只接受 `APP_ORIGIN`。用户通过 `https://ai.example.com` 打开控制台后，浏览器发出的写请求 `Origin` 是自定义域名，`require_csrf()` 会返回 403（`members.py` 的同类来源校验也一样）。当前域名只能读，不能完成控制台/门户的正常写操作；也没有任何按 Host 选择租户的逻辑，白标域名实际仍是平台域名的 TLS 别名。 |
| CR-04 | 中 | `backend/src/beework/api/custom_domains.py:63,115,137`、`backend/src/beework/models/custom_domains.py`、`frontend/src/pages/settings/CustomDomainPage.tsx` | `verification_token` 生成并展示，但校验只比较自定义域名与 `CUSTOM_DOMAIN_TARGET` 的解析地址，从不读取/校验 token。又因为多个租户共用同一 DNS 目标，任何租户都可以在合法所有者之前抢占一个已经指向平台入口的域名（或直接绑定 `CUSTOM_DOMAIN_TARGET` 本身；当前只拒绝 `APP_ORIGIN` 及其子域）。结果是合法租户收到 `custom_domain.taken`，或平台目标主机被租户绑定。应实现 TXT/专属 token 校验，并拒绝目标主机与保留主机。 |
| CR-05 | 中 | `backend/src/beework/schemas/custom_domains.py:11`、`backend/src/beework/api/custom_domains.py:100` | 更新已有绑定时 `row_version` 可以省略：条件写成 `payload.row_version is not None and ...`，因此旧客户端或并发页面不传版本就会直接覆盖，违背 `docs/architecture.md` 的“更新请求带 row_version，先 check_row_version”。应区分创建与更新：已有行必须带版本并调用 `check_row_version`；新建时只接受 `0`/`None` 的明确语义。 |
| CR-06 | 中 | `backend/src/beework/bootstrap_production.py:107-110` | 单租户 bootstrap 只在没有当前订阅时创建 enterprise 快照；如果库里已有一个 standard 订阅，它只改 `tenant.plan` 和 quotas/overage，不改 `TenantSubscription.entitlements`。权益读取以订阅快照为准，结果是单租户模式仍被 standard 锁定（如 `custom_domain`、多环境、MCP），与“固定租户使用 enterprise、全部权益打开”不符。应重建 enterprise 订阅快照或显式刷新 entitlements。 |
| CR-07 | 中 | `deploy/helm/beework/values.yaml`、`deploy/helm/beework/templates/_helpers.tpl` | Helm chart 没有暴露 `SINGLE_TENANT_NAME` / `SINGLE_TENANT_SLUG`，ConfigMap 也不注入这两个变量。单租户 Helm 安装只能使用默认 `BeeWork` / `default`，无法按客户设置固定租户名称和 slug；Compose 有这两个变量，两种部署能力不一致。 |
| CR-08 | 中 | `backend/src/beework/api/capabilities.py:413-419` | 复制 MCP capability 时只复制 `transport` / `url`，没有复制 `command` / `args`。复制一个 stdio 连接会得到 `transport="stdio"` 但命令为空的记录，随后保存/测试会以 `mcp.spawn_failed` 失败。应复制 stdio 字段并补测试。 |
| CR-09 | 中 | `backend/src/beework/api/custom_domains.py:53-56,195-206` | `custom_domain` 权益只在 PUT/verify 检查；GET 与 Caddy 的 `ask` 端点不检查。租户降级或移除加购后，已激活的绑定仍由 `ask` 返回 204，证书继续签发，权益失效没有生效。应在 ask（以及需要的读取路径）按当前订阅判断，或明确记录“已绑定保留”的产品例外。 |

#### 验证缺口（非代码 finding）

- 未执行 kind/k3d `helm install`，因此 CR-01 的运行时失败未被集群测试发现；本机 Docker 凭据不可用，`compose.prod` 冒烟仍未重跑。
- 未做真实浏览器 1440 / 768 / 390、200% 缩放和自定义域名端到端检查；前端只通过类型、lint、构建、i18n 与 renderer。
- `style:check` 的 `App.css` 5 处 px 字号为既有失败，仍需在 T-124 的完成记录中保留但不视为本轮引入。
