# T-124 部署：Helm、单机与私有化开关

**版本**：V1.0（生产门禁）　**依赖**：T-120、T-121、T-123　**PRD**：NFR-018、PLT-020 子域名、3.14.1 白标与自定义域名、8.3#15（MCP stdio 私有化）

## 范围

1. Helm chart：api、worker、web、迁移 Job、Ingress（`*.beework.ai` 泛域名 + 每租户子域名路由、自定义域名证书）、HPA、PodDisruptionBudget、资源限制、Secret 引用（不在 values 中放明文）。第三方引擎按各自官方 chart 部署，本 chart 只配置地址与密钥。
2. 单机部署：`compose.prod.yaml`（与开发 compose 分开）、TLS（反向代理）、初始化脚本（创建平台管理员、平台默认数据）。
3. 私有化开关（NFR-018）：关闭多租户（单租户模式：隐藏平台后台的租户运营与计费，开通一个固定租户）、关闭计费、开启 MCP stdio（T-072 预留）、放开 LDAP/工具的内网地址策略（显式配置的网段白名单）。
4. 白标：自定义域名（加购）绑定、证书签发流程说明。
5. 部署文档 `docs/ops/deploy.md`。

## 验收标准

- [ ] 在 kind 或 k3d 集群上 `helm install` 后冒烟测试通过；单机 compose.prod 冒烟测试通过。（Helm 部分未验证，转 T-185，不打勾）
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

### 第 3 轮

- 阶段：返修（第一批：CR-01、CR-05、CR-07、CR-08）
- 执行者：Agent（本地 CLI 会话）
- 日期：2026-12-03
- 结论：四条均已按 finding 修复并通过对应验证；CR-01 只做了静态与 Helm 渲染验证，镜像构建与集群运行未验证（见下）。CR-02、CR-03、CR-04、CR-06、CR-09 本轮未处理，状态维持「返修中」。

#### 逐条处理

**CR-01（高）已修复，运行时未验证**

- 改动文件：`backend/Dockerfile`、`frontend/Dockerfile.prod`、`frontend/nginx.prod.conf`、`deploy/helm/beework/values.yaml`、`deploy/helm/beework/templates/deployment-web.yaml`、`compose.prod.yaml`、`config/caddy/Caddyfile.prod`。
- 改法：后端镜像创建 uid/gid 101 的 beework 用户，把 `/app` 与 `/data/uploads` 归属改为 101，并以 `USER 101` 运行。前端改用 `nginxinc/nginx-unprivileged:1.27-alpine`，监听端口由 80 改为 8080（nginx 配置、EXPOSE、HEALTHCHECK、web Deployment 的 containerPort、compose.prod 的 expose、Caddy 反代同步）。chart 的 `podSecurityContext` 补 `runAsUser: 101`、`runAsGroup: 101`、`fsGroup: 101`（原 fsGroup 为 1000）。Service 仍是 80 端口，targetPort 指向命名端口 http，无需改。
- 验证：`helm lint`（默认值与单租户参数）0 个失败；`helm template` 退出码 0，渲染 15 个资源，api、worker、web、迁移 Job 四个工作负载均带 `runAsNonRoot: true` 与 `runAsUser: 101`，web 容器端口为 8080。helm 为 v3.16.2 官方二进制，下载到 /tmp 使用，未安装进系统。
- 未验证：本轮未构建后端或前端镜像，未拉取 nginx-unprivileged，未跑 `compose.prod` 冒烟，也没有 kind/k3d 实跑，所以 Pod 能否真正起来仍需有镜像仓库与集群的环境补验。
- 风险提示：开发 compose 与生产共用 `backend/Dockerfile`，开发环境已有的 `knowledge_uploads` 具名卷若是 root 属主，重建镜像后 uid 101 可能无法写入，需要在重建时一并处理（本轮按约束未重建任何服务）。Dockerfile 里 `groupadd/useradd` 带 `|| true`，失败会被吞掉，但最终靠数字 `USER 101` 生效，不依赖用户名存在。chart 没有为 `/data/uploads` 声明卷，多副本共享上传目录不在本批范围。

**CR-05（中）已修复**

- 改动文件：`backend/src/beework/api/custom_domains.py`、`backend/tests/test_custom_domains.py`。
- 改法：已有绑定行时，省略 `row_version` 返回 422 `conflict.row_version_required`；带了则调用统一的 `check_row_version`（不一致返回 409 `conflict.stale`）。首次创建不需要 `row_version`。前端本来就在更新时传 `binding.row_version`，无需改前端。
- 测试：新增 `test_update_without_row_version_is_refused`（首次绑定成功，省略版本更新被拒且数据未被覆盖，带正确版本更新成功）；`test_custom_domains` 定向 14 项通过，其中含既有的 `test_stale_row_version_is_a_conflict`。

**CR-07（中）已修复**

- 改动文件：`deploy/helm/beework/values.yaml`（新增 `config.singleTenantName` 默认 BeeWork、`config.singleTenantSlug` 默认 default）、`deploy/helm/beework/templates/_helpers.tpl`（ConfigMap 注入 `SINGLE_TENANT_NAME` / `SINGLE_TENANT_SLUG`）。默认值与 `compose.prod.yaml` 一致。
- 验证：默认渲染出 `BeeWork` / `default`；传 `--set config.multiTenantEnabled=false --set config.singleTenantName='Acme Corp' --set config.singleTenantSlug=acme` 后渲染出 `Acme Corp` / `acme`；两种参数下 lint 均通过。

**CR-08（中）已修复**

- 改动文件：`backend/src/beework/api/capabilities.py`、`backend/tests/test_mcp.py`。
- 改法：复制 MCP capability 时补复制 `command` 与 `args`（`args` 复制为新列表）。
- 测试：新增 `test_copying_a_stdio_connection_keeps_its_command_and_args`（把连接改成 stdio 后复制，副本的 transport、url、command、args 与源一致）；该用例、既有复制用例与 `test_mcp_stdio` 共 12 项通过。

#### 全量验证

- `ruff 0.14.0 check`（本机无 uvx，用 `ghcr.io/astral-sh/ruff:0.14.0` 容器）：全部通过。
- `./scripts/test-postgres.sh`：迁移升级、`alembic check`、降级到 base、再升级通过；全量 **2132 项通过**，耗时约 675 秒。
- 数字差异说明：第 1 轮记录为 2128 项，本轮为 2132，差 4。其中 2 项是本轮新增（CR-05、CR-08 各 1 项），另 2 项（`test_verification_needs_the_txt_record`、`test_the_deployment_target_cannot_be_used`）属于工作树里尚未提交的 CR-04 相关改动。main@117c912 的 2095 项基线本轮未重跑，不做对比。
- 注意：全量测试跑在完整工作树上，其中包含 CR-02、CR-03、CR-04、CR-06、CR-09 的未提交改动，而不是只含本轮提交内容的隔离副本。本轮提交里 `api/custom_domains.py` 与 `tests/test_custom_domains.py` 只含 CR-05 的部分（在 HEAD 基础上仅叠加 CR-05），这一精简版本没有单独跑过测试。

#### 提交范围

- 提交了本轮改动文件，另含本记录。`api/custom_domains.py`、`tests/test_custom_domains.py` 只暂存了 CR-05 的改动块；CR-03、CR-04、CR-09 的其余改动仍留在工作树，未提交、未经审查，后续轮次处理。
- 未提交 `.local/`，未 push。

### 第 4 轮

- 阶段：返修（第二批：CR-02、CR-09）
- 执行者：Agent（本地 CLI 会话）
- 日期：2026-12-03
- 结论：CR-02、CR-09 均已修复并通过定向测试与后端全量测试。CR-03、CR-04、CR-06 本轮未处理，状态维持「返修中」。

#### 开工时的工作树

开工时工作树里已有前序轮次留下的未提交改动，本轮在其基础上继续，没有重做：

- **CR-02 相关（已有）**：`tools/mcp_client.py` 的 `StdioMcpClient` 已改为最小环境变量白名单、独立临时 HOME / cwd、`close()` 时清理临时目录。
- **CR-09 相关（已有）**：`api/custom_domains.py` 的 `ask` 端点已增加 `has_entitlement` 校验，`test_custom_domains.py` 里已有对应的 patch 断言。
- **属于 CR-03 / CR-04 / CR-06 的未提交改动（未碰）**：`custom_domain_service.py`、`auth.py`、`api/members.py`、`bootstrap_production.py`、`schemas/custom_domains.py`，以及 `custom_domains.py` / `test_custom_domains.py` 里的 context 端点、TXT 校验、保留主机校验、`origin_is_allowed` 相关部分。

#### 逐条处理

**CR-02（高）已修复**

- 选择：**仅平台管理员可配置 stdio**，不做隔离 runner。
- 理由：
  1. 现有部署（Helm、compose.prod）没有可用于隔离 runner 的沙箱，做 runner 是单独的一个特性。
  2. 删环境变量不是安全边界。子进程与 API / Worker 同 uid 时，仍可读 `/proc/<父进程>/environ` 和容器内文件。所以工作树里已有的最小环境变量只作纵深防御，不作为本条的修复依据。
  3. 平台管理员本来就控制部署，不在这条威胁模型里。
- 改动文件：`backend/src/beework/api/capabilities.py`、`backend/src/beework/api/common.py`、`backend/src/beework/tools/mcp_client.py`（沿用已有改动，本轮未再改）、`backend/tests/test_mcp.py`、`backend/tests/test_mcp_stdio.py`。
- 改法：
  - `_apply_mcp_fields` 新增必填参数 `platform_admin`。transport 为 stdio 且不是平台管理员时返回 403 `capability.stdio_platform_admin_only`，且发生在写入任何字段之前。
  - `create_mcp` / `update_mcp` 通过 `get_current_user` 取当前用户并传入 `user.is_platform_admin`。
  - `make_current_user_response` 里 `deployment.mcp_stdio` 改为「开关已开且当前用户是平台管理员」，因此前端 `McpFormPage` 的 stdio 选项自动只对平台管理员显示，前端未改。
- 测试：
  - `test_mcp_stdio`：新增子进程不继承 `DATABASE_URL` / `AUTH_SECRET` / `MODEL_CREDENTIALS_SECRET`、cwd 与 HOME 为临时目录且关闭后删除；新增表单拒绝非平台管理员；既有 3 处调用补 `platform_admin=True`。共 12 项通过。
  - `test_mcp`：新增租户管理员创建 / 改写 stdio 命令被 403 且库内命令未变、平台管理员可创建、租户管理员仍可把连接改回 HTTP；新增 `/auth/me` 只对平台管理员返回 `mcp_stdio=true`。共 47 项通过。
  - 开发过程中一个新用例首次失败，原因是测试里 `login()` 会清 cookie，旧 CSRF 令牌失效，已改为切回租户管理员时重新登录，不是产品代码问题。
- 已知限制（如实记录）：
  - 平台管理员配置的 stdio 命令仍以 API / Worker 的 uid 和文件系统运行，没有沙箱。
  - 运行时（`client_for`）只检查部署开关，不再检查连接是谁创建的。没有数据迁移去清理旧记录；该特性在本分支内才引入、尚未发布，预期没有历史 stdio 行。若有环境在前几轮手工建过 stdio 连接，需要人工核对。
  - 租户管理员对已有 stdio 连接发 PUT（即使只想改名称、描述或勾选工具）也会被 403，因为 PUT 里 transport 仍是 stdio。当前只能由平台管理员改。这是收紧的副作用，未单独放行。

**CR-09（中）已修复**

- 选择：GET 与 ask 都按当前订阅校验 `custom_domain` 权益，降级后拒绝（未采用「已绑定保留」的例外）。
- 改动文件：`backend/src/beework/api/custom_domains.py`、`backend/tests/test_custom_domains.py`。
- 改法：
  - `GET /tenant/custom-domain` 调 `ensure_entitlement`，无权益返回 403 `plan.feature_locked`（本轮新增）。
  - `GET /public/custom-domain/ask` 在行存在后再查 `has_entitlement`，无权益返回 404，不再签发证书（沿用工作树已有改动，本轮复核并纳入提交）。
  - DELETE 不加门禁，降级后租户仍可解绑。
- 测试：新增 `test_a_downgraded_tenant_loses_the_binding`（active 绑定降级后 GET 403、ask 404、DELETE 仍 204）。`test_verification_activates_the_binding_for_on_demand_tls` 里补了 ask 在无权益时 404 的断言。
- 未验证：前端 `CustomDomainPage` 未改，GET 返回 403 时会走既有的错误条加重试；未在真实浏览器里确认该状态的呈现。设置页的「自定义域名」标签对无权益租户仍显示，本轮未处理。

#### 验证

- `ruff 0.14.0`（容器）：全部通过。中途发现 `test_custom_domains.py` 的 import 排序问题，已用 `ruff --fix` 修复。
- 定向测试（完整工作树）：`test_mcp` 47、`test_mcp_stdio` 12、`test_custom_domains` 15，均通过。
- 暂存版本隔离验证：把暂存区内容导出到临时目录，ruff 通过。`test_custom_domains` 13、`test_mcp` 47、`test_mcp_stdio` 12 均通过。这一版里 `custom_domains.py` / `test_custom_domains.py` 只含 CR-09 与已提交的 CR-05。
- 后端全量 `./scripts/test-postgres.sh`：迁移升级、`alembic check`、降级到 base、再升级通过，全量 **2137 项通过**，耗时约 657 秒。
- 数字差异：第 3 轮 2132 项，本轮 2137，差 5，正好是本轮新增的 5 个用例（`test_mcp` 2、`test_mcp_stdio` 2、`test_custom_domains` 1）。main@117c912 的 2095 项基线本轮未重跑，不做对比。
- 注意：全量测试跑在完整工作树上，里面仍包含 CR-03、CR-04、CR-06 的未提交改动，不是只含本轮提交内容。精简提交版本只做了上述三个文件的定向测试，没有单独跑全量。
- 未连任何真实第三方引擎；未重启或重建任何常驻服务；未构建镜像。

#### 提交范围

- 提交：`api/capabilities.py`、`api/common.py`、`tools/mcp_client.py`、`tests/test_mcp.py`、`tests/test_mcp_stdio.py`，另含 `api/custom_domains.py` 与 `tests/test_custom_domains.py` 中只属于 CR-09 的改动块，以及本记录。
- 未提交（留在工作树）：`custom_domain_service.py`、`auth.py`、`api/members.py`、`bootstrap_production.py`、`schemas/custom_domains.py`，以及上述两个文件里属于 CR-03 / CR-04 的其余改动块。这些未经审查，留待后续轮次处理。
- 未提交 `.local/`，未 push。

### 第 5 轮

- 阶段：返修（第二批 B：CR-03、CR-04、CR-06）
- 执行者：Agent（本地 CLI 会话）
- 日期：2026-12-04
- 结论：CR-03、CR-04、CR-06 已按 finding 修复，后端定向测试与全量测试通过。CR-03 / CR-04 涉及的浏览器行为与真实 DNS 未验证，标注为**待 Leo 浏览器验收**。至此 CR-01 至 CR-09 均已处理，状态改为「待复验」。

#### 开工时的工作树

开工时工作树里有前序轮次留下的未提交改动，本轮在其基础上继续，没有重做：

- **已有（CR-03）**：`custom_domain_service.py`（`normalize_host`、`host_of_header`、`host_of_origin`、`active_tenant_for_host`、`origin_is_allowed`）；`auth.py` 的 `require_csrf` 与 `api/members.py` 的邀请接受改用 `origin_is_allowed`；`api/custom_domains.py` 的 `/public/custom-domain/context` 端点。
- **已有（CR-04）**：`_resolve_txt`、`_verification_name`、`verify` 里的 TXT 校验、`schemas/custom_domains.py` 的 `dns_record_name`、`normalize_domain` 拒绝部署目标主机。
- **已有（CR-06，不完整）**：`bootstrap_production.py` 在订阅已存在时就地覆盖 `plan_version_id` 与 `entitlements`。
- **已有（测试）**：`test_verification_needs_the_txt_record`、`test_the_deployment_target_cannot_be_used`、`put()` 的 `origin` 参数，以及 verify 用例里的 context / origin 断言。
- 这些已有改动在开工前没有跑过全量测试，也没有审查。

#### 逐条处理

**CR-03（高）已修复（后端有测试；浏览器端未验）**

- 问题拆成两半：来源校验（已有）和按 Host 选租户（本轮新增）。
- 本轮新增：
  - `custom_domain_service.custom_domain_tenant_for_request(db, request)`：取请求 Host，平台自身主机返回 None，其余按「状态 active 且租户 active 的绑定」查租户。
  - `auth._resolve_tenant_membership`：请求落在白标主机上时，该主机所属租户**决定**工作区。没带 `X-Tenant-ID` 时直接用它，不再因多租户成员而 400。带了且与主机租户不一致返回 403「此域名只能访问其所属的企业工作区」，客户端无法用头把白标主机上的请求转到别的租户。
  - 前端 `api.ts` 新增 `hostTenantId()`（读 context 端点，失败或 404 为 null，结果缓存到页面生命周期）。`App.tsx` 在启动 `/auth/me` 时并行读取，登录与 MFA 登录后也读取。当前用户是该租户成员时选中它，覆盖 localStorage 里上次的工作区。`finishLogin` 因此改成 async，两个调用处加了 `await`。
- 沿用已有改动：`require_csrf` 与邀请接受的来源校验通过 `origin_is_allowed`，只接受 `https` 且为 active 绑定的主机。
- 测试（`test_custom_domains.py`，新增 2 项）：
  - `test_a_white_label_host_selects_its_tenant`：多工作区成员在平台主机不带头为 400，在白标主机不带头为 200，带头一致 200，带头指向别的租户 403，绑定 pending 后不再解析。
  - `test_a_white_label_origin_needs_an_active_binding`：不存在或 pending 的绑定带该 Origin 为 403，active 后 200，别的域名与 `http://` 均 403。
- 已知限制：
  1. `origin_is_allowed` 接受**任一** active 白标域名的 Origin，没有要求 Origin 与请求 Host 一致。写请求仍要过 CSRF 双提交令牌，跨站页面读不到平台域名的 CSRF cookie，所以不构成绕过，但这个检查比「Origin 必须等于本次 Host」宽。没有进一步收紧。
  2. Host 依赖入口透传。读了 `config/caddy/Caddyfile.prod`（`reverse_proxy` 默认透传 Host）和 Helm `ingress.yaml`（按 host 路由到 api / web），**没有真实跑过**入口。
  3. 只接通了控制台 `get_tenant_membership` 这条路径和 SPA 启动。AI 门户（`PortalApp`）与 `/h5`、`/v1` 公开路由如何选租户没有检查，没有改动。
  4. 邀请 / 重置密码邮件里的链接仍然用 `APP_ORIGIN`，未改。
  5. 平台主机上每次启动会多一个返回 404 的 context 请求（浏览器控制台会显示），预期行为。
  6. 白标域名是另一个 origin，session cookie 不共享，用户需要在该域名下单独登录。
- 待 Leo 浏览器验收：通过白标域名登录、切换页面、做写操作（保存设置、邀请接受）不出现 403；多工作区账号在白标域名下直接进入所属租户。

**CR-04（中）已修复（后端有测试；真实 DNS 未验）**

- 沿用已有改动：verify 要求域名解析到部署目标，**并且** `_beework-verification.<域名>` 的 TXT 记录包含该行的 `verification_token`；缺失返回 409 `custom_domain.txt_missing`。
- 本轮新增：
  - 保留主机：除 `CUSTOM_DOMAIN_TARGET` 外，`PUBLIC_API_URL` 的主机也拒绝（422）。
  - 域名变更时重新生成 `verification_token`，旧域名的 TXT 不能用于新域名。
  - `dnspython` 此前只是 `email-validator` 的传递依赖，现在在 `requirements.txt` 声明为直接依赖（`>=2.6,<3`）。`requirements.lock` 里 `dnspython==2.9.2` 与哈希不变，只手工改了 `# via` 注释；**没有重新跑 pip-compile**。
  - 前端域名页展示 TXT 记录名和记录值，`dnsHelp` 文案改为两步（CNAME + TXT），中英文同步。
- 测试：新增 `test_a_wrong_txt_value_does_not_verify`（别的令牌不通过）、`test_reserved_hosts_cannot_be_bound`（`PUBLIC_API_URL` 主机与 `localhost`）、`test_changing_the_domain_issues_a_new_token`。
- 已知限制：TXT 查询在测试里是桩替换，**没有对真实 DNS 做过查询**。`_resolve_txt` 使用系统解析器，且验证请求在 API 进程内同步查询，超时 5 秒。

**CR-06（中）已修复**

- 已有改动是对现有订阅就地覆盖 `plan_version_id` 与 `entitlements`，每次启动都会执行，会改写历史快照，也会抹掉私有部署里管理员特批的权益。本轮替换为：当前订阅的套餐不是 `enterprise`（或没有订阅）时，用 `create_subscription` 重建企业版快照，旧快照作为历史保留。已经是企业版时不改权益，只照旧去掉配额上限。
- 改动文件：`backend/src/beework/bootstrap_production.py`。
- 测试：`test_deployment.py` 新增 `test_it_replaces_a_non_enterprise_subscription_snapshot`：先有 standard 快照且 `custom_domain` 权益为关；bootstrap 两次后权益开、`tenant.plan` 为 enterprise、当前订阅 1 条、总订阅 2 条（幂等）。

#### 改动文件

- 后端源码：`custom_domain_service.py`（新文件）、`auth.py`、`api/members.py`、`api/custom_domains.py`、`schemas/custom_domains.py`、`bootstrap_production.py`、`requirements.txt`、`requirements.lock`。
- 后端测试：`tests/test_custom_domains.py`、`tests/test_deployment.py`。
- 前端：`src/api.ts`、`src/App.tsx`、`src/pages/settings/CustomDomainPage.tsx`、`src/i18n/zh-CN/settings.json`、`src/i18n/en/settings.json`。
- 文档：本记录。
- 其中「已有」改动按上文划分，本轮新增的是 `custom_domain_tenant_for_request`、`auth.py` 的主机选租户、保留主机、token 重新生成、依赖声明、全部前端改动、CR-06 的重写，以及本轮新增的 6 项测试（`test_custom_domains` 5 项、`test_deployment` 1 项）。

#### 验证

- `ruff 0.14.0`（容器）：全部通过。
- 定向测试（一次性容器）：`test_custom_domains` 20 项、`test_deployment` 18 项，均通过。
- 后端全量 `./scripts/test-postgres.sh`：迁移升级、`alembic check`、降级到 base、再升级通过，全量 **2143 项通过**，耗时约 568 秒。
- 数字差异：第 4 轮 2137，本轮 2143，差 6，正好是本轮新增的 6 个用例（`test_custom_domains` 5、`test_deployment` 1）。第 1 轮 2128、第 3 轮 2132 的差异已在前几轮记录。main@117c912 的 2095 项基线本轮未重跑，不做对比。
- 前端（在现有 web 容器内执行，未重启）：`tsc -b` 通过；`npm run lint` 0 error、12 条 warning，分布在 `assistants/`、`platform/`、`portal-admin/`、`portal/` 下，**不在本轮改动的文件里**，视为既有；`npm run build` 通过；`i18n:check` 通过（31 个命名空间）。`style:check` 仍是 `App.css` 5 处 px 字号的既有失败，非本轮引入。
- 未连任何真实第三方引擎；未重启或重建任何常驻服务；未构建镜像；未做真实浏览器检查（1440 / 768 / 390、200% 缩放均未做）。
- 中途一次：脚本分两段应用，第一段在 `App.tsx` 的锚点上断开，后端源码与 `api.ts` 已落盘而其余未改。已核对落盘内容，再用「全部匹配才写入」的方式补完，没有重复改动。

#### 提交范围

- 提交本记录所列后端、前端与文档文件。本轮第一次把 CR-03、CR-04、CR-06 的全部改动（含前几轮留在工作树里的部分）一并提交，因此提交内容就是已跑完全量测试的完整工作树。
- 未提交 `.local/`，未 push。

### 第 6 轮

- 阶段：CR-01 运行时验证（第 3 轮遗留：镜像构建与非 root 运行从未实测）
- 执行者：Agent（本地 CLI 会话）
- 日期：2026-12-04
- 结论：**部分通过**。非 root 运行、API 健康、新卷上传目录可写已实测通过；**默认 `Caddyfile.local` 仍指向 `web:80`，经代理访问前端返回 502（RV-01，未通过）**；root 属主的旧卷在升级后 uid 101 写入失败（RV-02，已复现）。按任务要求本轮不改代码，两条缺陷待另行派单。建议状态转「返修中」；看板与 `docs/development-status.md` 按指示本轮未改，由负责人同步。

#### CR-01 运行时验证

验证对象：分支 `task/T-124-deployment`，HEAD `9a862f6`；开工与收尾时 `git status --short` 均为空。

**环境与方法**

- 镜像：用 `compose.prod.yaml` 构建 api / worker / migrate（同一个 `backend/Dockerfile`，三个标签）与 web（`beework-web-prod`），全部成功，日志无 error。耗时约 20 分钟（pip 与 nginx-unprivileged 层下载慢，未换镜像源）。架构为 linux/arm64（pip 取的是 aarch64 wheel），amd64 未构建。
- 环境文件：由 `.env.prod.example` 生成到 `/tmp/beework-prodsmoke/env.prod`（7 处 CHANGE_ME 换成随机值），没有读取或使用仓库的 `.env.prod`。
- 隔离：项目名 `beework-prodsmoke`；通过 `/tmp/beework-prodsmoke/override.yaml` 把 proxy 端口换成 127.0.0.1:18080 / 18443，仓库文件未改。主栈占用 5173/8000/5432/6379/3310/4000/8025，与冒烟端口不冲突。
- 启动：`up -d --no-build`；migrate 以 uid 101 跑完 `alembic upgrade head` 与 bootstrap，退出码 0（日志可见升级到 `0099_mcp_stdio`）；api 变为 healthy。

**逐项结果**

| 验证点 | 结果 | 证据 |
|---|---|---|
| 构建 api / worker / web 镜像 | 通过 | 四个镜像均 Built，无报错 |
| ① 容器进程用户为 101 | 通过 | api、worker：`uid=101(beework) gid=101(beework)`；web：`uid=101(nginx)`；三者 `/proc/1/status` 的 Uid / Gid 均为 101 |
| ② API 健康检查 | 通过 | 容器内 `/health/ready` 返回 200 `{"status":"ok","dependencies":{"postgres":"ok","valkey":"ok"}}`；compose healthcheck 为 healthy；经代理 `https://localhost:18443/health/ready` 返回 200 |
| ③ web 能打开 | **未通过（默认配置）** | web 容器自身 healthy，容器内 `/healthz` 返回 ok，api 容器访问 `web:8080/` 返回 200、`web:80` 被拒；但经代理 `https://localhost:18443/` 返回 **502**，Caddy 日志 `dial tcp 172.20.0.4:80: connect: connection refused`。见 RV-01 |
| ④ 上传目录可写（新卷） | 通过 | 全新 `uploads` 卷：`/data/uploads` 属主 101:101；api、worker 内 `touch` 与 `rm` 均成功，文件属主 101 |
| ④' 升级场景：root 属主的旧卷 | **未通过** | 非空、root 属主的卷挂到 `/data/uploads`，uid 101 `touch` 返回 `Permission denied`。见 RV-02 |

**Findings**

| 编号 | 严重度 | 涉及文件 | 问题与失效机制 |
|---|---|---|---|
| RV-01 | 高 | `config/caddy/Caddyfile.local` | web 已改监听 8080，`Caddyfile.prod` 已同步成 `web:8080`，但 `Caddyfile.local` 第 13 行仍是 `reverse_proxy web:80`。而 `.env.prod.example` 与 `compose.prod.yaml` 默认使用的正是 `Caddyfile.local`，所以按默认配置起栈后前端页面返回 502（API 路径正常）。诊断：用 /tmp 下副本只把 `web:80` 改成 `web:8080`，`https://localhost:18443/` 返回 200 并给出 index.html；仓库文件未改。推断（未实际运行）：`scripts/check_prod_compose.sh` 的前端检查 `curl --fail https://${domain}/` 在默认配置下会失败。其余配置、Helm 与 docs/ops 中的端口引用已 grep 过，未再发现遗留的 80 端口引用。 |
| RV-02 | 中 | `backend/Dockerfile`、`compose.prod.yaml`（缺少属主修复步骤） | 镜像只对镜像内 `/data/uploads` 做了 `chown`，Docker 仅在首次挂载**空**卷时才把该属主复制进去。已有数据且属 root 的 `uploads` 卷（例如此前以 root 运行的镜像用过的卷）在升级到 `USER 101` 后无法写入。已复现；一次性 `docker run --user 0 ... chown -R 101:101 /data/uploads` 后写入恢复。新装不受影响。compose.prod 与文档没有升级时的属主修复步骤；是否写入 `docs/ops/deploy.md` 或加 init 步骤待决定。第 3 轮提到的开发 compose `knowledge_uploads` 同理，本轮未碰主栈，没有检查它的实际属主。 |

**测试过程中的无效项（如实记录）**

- 第一次补测「root 属主卷」用的是**空**卷，写入成功。原因是 Docker 首次挂载空卷会把镜像里 `/data/uploads` 的属主（101）复制进去，所以那次没有测到警告场景，不计入结果。随后改用带 `existing.txt`、属主为 root 的非空卷，才复现出 RV-02。
- 第一次启动脚本因 zsh 不拆分变量报 rc=127，没有任何容器启动，已改用 shell 函数重跑。

**未验证**

- kind / k3d 的 `helm install`：本机没有集群，Pod 的 `runAsNonRoot` 准入与实际拉起仍未验证；`/data/uploads` 在 chart 中没有卷声明，Helm 路径下 RV-02 是否适用未验证。
- `Caddyfile.prod`（含 `web:8080`、on-demand TLS）：冒烟用的是 `Caddyfile.local` + `tls internal`，`Caddyfile.prod` 没有运行过。
- 没有用浏览器打开页面，只用 curl 看了状态码与 HTML 开头；没有登录或做写操作。
- worker 只确认容器 Up（无 healthcheck），没有检查其日志。
- 没有原样运行 `scripts/check_prod_compose.sh`，其中管理员存在性与单租户检查本轮没跑；冒烟只用了默认的多租户模式。
- 只验证了 linux/arm64；未做多副本、对象存储（S3）、Dify / Langfuse 等真实引擎连通。

**清理与主栈核对**

- 冒烟项目 `docker compose -p beework-prodsmoke down`（不带 `-v`）后，只删除了带 `com.docker.compose.project=beework-prodsmoke` 标签且名称以 `beework-prodsmoke_` 开头的卷，另删了两个测试用的临时卷；冒烟的容器与网络已清空。
- 一个匿名卷 `ce2399a0…` 出现在卷列表里：创建于 2026-12-03T16:42:46Z（冒烟窗口内），无标签、没有任何容器引用、内容为空，`litellm-db-init` 所用的 `postgres:17-alpine` 声明了 `VOLUME`。主栈容器 StartedAt 与快照一致，没有被重建，所以不是主栈在此时创建的。归属是推断，没有标签可证明；确认为空后已删除。
- 主栈：8 个容器名称与 ID 与开工快照一致，StartedAt 与重启次数不变，卷与网络列表与快照一致，`curl http://127.0.0.1:5173` 返回 200。全程未对主栈任何容器、卷、网络执行操作。
- 保留未删：镜像 `beework-prodsmoke-{api,worker,migrate}:latest`、`beework-web-prod:latest`，以及 `/tmp/beework-prodsmoke/`（含一次性随机密钥的 `env.prod`，权限 600）。`compose.prod.yaml` 里 web 的 `image: beework-web-prod` 不带项目名前缀，所以该镜像标签不属于 `beework-prodsmoke` 项目。
- 不推送；本轮没有改任何代码，只追加本记录。

### 第 7 轮

- 阶段：返修（修复第 6 轮 CR-01 运行时验证发现的 RV-01、RV-02，对应 BUG-015、BUG-016）
- 执行者：Agent（本地 CLI 会话）
- 日期：2026-12-04
- 结论：RV-01、RV-02 均已修复并复现验证通过；BUG-015、BUG-016 状态改为「已修复待复验」。Helm 路径未改（原因见下），`Caddyfile.prod` 只做了语法校验，未实测。建议状态转「待复验」。看板与 `docs/development-status.md` 按任务指示本轮未改，由负责人同步。

#### 改动

修复提交 `adaed7b`（T-124 第7轮）：`compose.prod.yaml`、`config/caddy/Caddyfile.local`、`docs/ops/deploy.md`；文档提交含 `docs/tasks/BUGS.md` 与本记录。无后端代码改动，无迁移。

**RV-01：`web:80` 残留（BUG-015）**

全仓库（排除 node_modules、.git、.venv）按 `web:80`、`targetPort/containerPort: 80`、`listen 80`、`EXPOSE 80`、`80:80`、`port: 80` 等多个模式搜索，逐个核对：

| 位置 | 处理 | 原因 |
|---|---|---|
| `config/caddy/Caddyfile.local:13` `reverse_proxy web:80` | **已改为 `web:8080`** | web 容器监听 8080（`frontend/nginx.prod.conf` `listen 8080`），这是唯一的真残留；它是 `compose.prod.yaml` 与 `.env.prod.example` 的默认 Caddyfile |
| `config/caddy/Caddyfile.prod:19、38` | 不改 | 已是 `web:8080` |
| `compose.prod.yaml:68` `"80:80"` | 不改 | proxy 自己对外的 HTTP 端口，不是 web |
| `deploy/helm/beework/values.yaml:174` `service.web.port: 80` | 不改 | Service 对外端口；`deployment-web.yaml` 的 Service `targetPort: http` 指向容器 8080（`helm template` 渲染已核对），Ingress 使用 Service 端口，链路正确 |
| `deployment-web.yaml:39` `containerPort: 8080` | 不改 | 已正确 |
| `docs/tasks/T-124-deployment.md` 第 6 轮中的 `web:80` | 不改 | 历史记录，按规则只追加不改写 |
| `docs/ops`、`scripts`、`ops`、`README.md`、`.env.prod.example` | 无命中 | 没有同类引用 |

**RV-02：uploads 卷属主（BUG-016）**

- `compose.prod.yaml` 新增 `uploads-init`：`postgres:17-alpine`（本文件已使用的镜像，无新依赖）、`user: "0:0"`、`chown -R 101:101 /data/uploads`、`restart: "no"`；`cap_drop: ALL`，只加回 `CHOWN`、`DAC_OVERRIDE`、`FOWNER`（实测足够）。`migrate`、`api`、`worker` 均以 `service_completed_successfully` 依赖它。每次 `up` 都会运行，幂等。
- `docs/ops/deploy.md`：「启动与升级」补 `uploads-init` 说明；「数据与密钥」补 uploads 属主与 Helm 说明。
- **Helm 未改**：chart 没有为 `/data/uploads` 声明任何卷（`helm template` 输出中无 `volumes`、`volumeMounts`、PVC、emptyDir），Pod 内该目录只是镜像层，属主已由镜像的 `chown` 保证，不存在 root 属主旧卷问题；`values.yaml` 默认 `config.objectStore: s3`。给无卷的 chart 硬加 initContainer 没有对象，所以不改，已在 `deploy.md` 写明。若以后加 PVC，`podSecurityContext.fsGroup: 101` 由 kubelet 修正属主，不支持 fsGroup 的卷类型才需要 initContainer。
- **开发 `compose.yaml`（只读检查，未改）**：api、worker 与生产共用 `backend/Dockerfile`，`knowledge_uploads` 同样挂 `/data/uploads`，无 `user:` 覆盖。运行中的主栈 api、worker 容器是 root（`id` 为 uid=0），`knowledge_uploads` 卷内 `/data/uploads` 及其内容属 `0:0`。结论：现在没问题（root 可写）；但主栈今后若用新 Dockerfile（`USER 101`）重建，会遇到与 RV-02 同类的写入失败。**这是有隐患，未处理**，需另行决定是给开发 compose 加同样的 init 服务，还是重建前手动 chown。注：试图用 `docker image inspect` 取镜像的 User 字段时模板报错，没有取到，这个结论依据的是运行中容器的 `id` 输出。

#### 验证证据

隔离冒烟：项目 `beework-prodsmoke`，端口 127.0.0.1:18080/18443（沿用第 6 轮 override），环境文件 `/tmp/beework-prodsmoke/env.prod`，`up -d --no-build` 复用第 6 轮镜像。

| 验证点 | 结果 | 证据 |
|---|---|---|
| 静态：`docker compose config -q` | 通过 | rc=0；展开结果里 `uploads-init` 与 migrate/api/worker 的依赖正确 |
| 静态：Caddyfile.local、Caddyfile.prod 语法 | 通过 | `caddy:2.8.4-alpine` 的 `caddy validate`，两份均 `Valid configuration`。**Caddyfile.prod 未实际运行**（on-demand TLS 需公网域名） |
| 静态：`helm lint` / `helm template` | 通过 | `alpine/helm:3.16.2`；lint 0 failed（仅提示缺 icon）；template rc=0；chart 未改 |
| RV-02 对照（修复前路径） | 复现 | 造非空 root 属主卷（含 `existing.txt`、`tenants/t1/a.bin`，属主 0:0，755）：`--user 101:101` `touch` 返回 `Permission denied` |
| RV-02 旧卷走新部署路径 | 通过 | `uploads-init` 与 migrate 退出码 0，api healthy；api、worker（uid 101）内：卷与旧文件属主均为 101:101，旧内容 `old` 完好，`touch`、`mkdir -p`、覆盖写旧文件均成功 |
| RV-02 新装空卷路径 | 通过 | `down -v` 后从零 `up`：`uploads-init` 与 migrate 退出 0，api healthy；卷属主 101:101，api、worker 内写入与建子目录成功 |
| 幂等 | 通过 | 旧卷场景里 `up` 被误执行了两次（我一次回复里输出了两个命令块，CLI 都执行了），第二次 `uploads-init` 在已修复的卷上重跑，退出 0，数据与属主不变；这是计划外但有效的重跑证据 |
| RV-01 经代理访问前端 | 通过 | `https://localhost:18443/` 返回 200 并给出 index.html（旧卷场景与新装场景各一次）；`/health/ready` 经代理 200；HTTP 18080 返回 308 跳转 https |
| 代理日志 | 无错误 | 唯一命中是 `stapling OCSP` warn（本地自签证书无 OCSP 服务），不是代理错误；我最初的 grep 因匹配 `error` 字段名才命中它 |

#### 测试

- 后端静态检查：`ghcr.io/astral-sh/ruff:0.14.0` 容器跑 `ruff check .`，All checks passed（本机无 uvx）。
- 全量：`./scripts/test-postgres.sh`，**Ran 2143 tests in 518.050s，OK，TEST_RC=0**（含迁移升降级与 `alembic check`）。测试在工作树上跑，本轮没有后端代码改动。
- 定向：`test_deployment`、`test_custom_domains`、`test_security_hardening`、`test_object_store`，Ran 57 tests，OK。输出中的 `ScannerUnavailable` 与 `infected upload quarantined` 是用例里故意触发的日志，不是失败。
- 无效项（如实记录）：定向测试前两次失败都是我调用有误。第一次把输出里被遮蔽的占位串当连接串，SQLAlchemy 解析失败；第二次用 `tests.xxx` 包路径，`test_object_store` 里的 `import test_knowledge_documents` 找不到（需要 `tests/` 在 `sys.path`，全量用 `discover -s tests` 所以没问题），2 个 error。均未涉及被测代码；改用脚本里的 `TEST_URL` 并设置 `PYTHONPATH=/app/src:/app/tests` 后通过。
- 全量测试脚本只在主栈 postgres 内建、删一次性库 `beework_test`，并用 `docker compose run --rm` 起一次性容器，没有重启主栈常驻服务；跑完无 `api-run` 残留容器。

#### 未验证

- `Caddyfile.prod` 的真实运行（含 on-demand TLS）：只做了语法校验。
- Helm：没有集群，`helm install` 与 Pod 实际拉起未验；Helm 路径的 RV-02 结论依据是 chart 无卷声明，不是实测。
- 没有原样运行 `scripts/check_prod_compose.sh`；冒烟用的是等价的 curl 检查，管理员存在性与单租户检查本轮没跑。
- 只验证了 linux/arm64；没有浏览器打开页面，没有登录或做写操作；worker 只确认容器 Up，没看其日志。
- 大体量 uploads 卷上每次部署 `chown -R` 的耗时没有测（测试卷只有几个文件）。
- 开发 `compose.yaml` 的同类隐患只做了只读检查，未处理。

#### 清理与主栈核对

- 冒烟项目 `down -v`（只作用于 `beework-prodsmoke` 项目，卷名均带该前缀）：无残留容器、卷、网络；`docker ps -a` 无 `prodsmoke`、`api-run` 容器。
- 主栈 8 个容器 ID、StartedAt、重启次数、卷、网络与本轮开工前快照逐项 diff 为空；`curl http://127.0.0.1:5173` 返回 200。全程没有对主栈容器、卷、网络执行重启、重建或删除。
- 保留未删：镜像 `beework-prodsmoke-{api,worker,migrate}:latest`、`beework-web-prod:latest`，以及 `/tmp/beework-prodsmoke/`（含随机密钥 `env.prod`，权限 600）。
- 不 push。

### 第 7 轮补充：开发栈同类隐患处理

- 阶段：返修补充（处理第 7 轮「未验证」与 RV-02 小节中遗留的开发 `compose.yaml` 同类隐患）
- 执行者：Agent（本地 CLI 会话）
- 日期：2026-12-04
- 结论：已处理并在隔离环境验证通过。第 7 轮中「开发 compose.yaml 的同类隐患……未处理」一条（第 374 行、第 407 行）是当时的状态，历史记录不改写，以本节为准。对运行中的主栈没有任何操作，改动要到下次重建或 `up` 主栈时才生效。看板与 `docs/development-status.md` 本补充未改，由负责人同步。

#### 改法

只改 `compose.yaml`（净增 25 行，无删除，无其他内容改动）：

- 新增 `uploads-init`：与 `compose.prod.yaml` 同款——`postgres:17-alpine`（开发栈 `litellm-db-init` 已在用，无新依赖）、`user: "0:0"`、`entrypoint: ["sh", "-c"]`、`command: ["chown -R 101:101 /data/uploads"]`、`restart: "no"`、`cap_drop: ALL` 后只加回 `CHOWN`、`DAC_OVERRIDE`、`FOWNER`。与生产唯一的区别是挂载的卷名：`knowledge_uploads:/data/uploads`（生产是 `uploads`）。
- `api` 与 `worker` 的 `depends_on` 各加 `uploads-init: condition: service_completed_successfully`。
- 没有给 `migrate` 加依赖：开发栈没有 `migrate` 服务，迁移在 `api` 的启动命令里执行。
- 没有改 `web`、`mailpit`、`litellm`、`postgres`、`valkey` 及各 profile 服务。

#### 验证证据

| 验证点 | 结果 | 证据 |
|---|---|---|
| 静态：`docker compose -f compose.yaml config -q` | 通过 | rc=0；服务列表含 `uploads-init` |
| 渲染后依赖 | 通过 | 展开后 `api`、`worker` 的 `depends_on` 都含 `uploads-init: service_completed_successfully`（`required: true`），原有的 postgres、valkey（worker 还有 api）依赖保留 |
| 对照（无 init） | 复现 | 隔离命名卷里预置 root 属主（0:0）的非空内容（`existing.txt`、`tenants/t1/a.bin`）。`--user 101:101` 的 `touch` 返回 `Permission denied`，rc=1 |
| 经 init，旧卷 | 通过 | 最小隔离 compose（项目 `t124-uploads-verify`）：`uploads-init` 段用脚本从 `compose.yaml` 原样抽出，再加一个 uid 101 的消费容器，依赖条件同为 `service_completed_successfully`。`uploads-init` 退出码 0；消费方看到卷和旧文件属主都是 101:101，旧内容 `old` 完好，`touch`、`mkdir -p`、新建文件、覆盖写旧文件均成功（`WRITE_OK`，rc=0）；root 视角核对修复后卷内全部属主为 101:101 |
| 幂等 | 通过 | 第二次运行：`uploads-init` 再次退出 0，属主与数据不变（读到上一轮覆盖写的 `changed`），消费方写入成功 |
| 拆净 | 通过 | `down -v --remove-orphans` 并删除预置卷；无 `t124` 开头的容器、卷、网络残留 |
| 主栈不受影响 | 通过 | 前后快照对比：8 个容器的 ID、StartedAt、重启次数逐项一致；卷与网络列表一致；`curl http://127.0.0.1:5173` 返回 200 |

验证脚本留在 `/tmp/t124-uploads-verify/run.sh`（不在仓库内）。

#### 生效时机

本次只改了文件，没有重建或重启主栈。主栈当前的 api、worker 仍是旧容器（root 运行），不受影响。下次对开发栈执行 `docker compose up`（含重建）时，`uploads-init` 会先跑一遍，再启动 `api`、`worker`，所以今后用新 Dockerfile（`USER 101`）重建时，`knowledge_uploads` 卷会自动修正属主，不用手动 chown。

#### 未验证

- 没有在真实开发栈上跑过：没有对真实的 `knowledge_uploads` 卷执行 `uploads-init`，也没有用新镜像重建 api/worker。隔离验证用的是 `postgres:17-alpine` 消费容器，不是真实 api/worker 镜像。
- 没有验证 `compose.yaml` 改动后，下次 `up` 是否会因配置变化重建 api/worker（`depends_on` 变化是否改变服务配置哈希，未实测）。
- 隔离验证用的是外部命名卷，不是 compose 自己管理的 `knowledge_uploads` 卷。属主复制规则对两者相同，但没有逐一实测。
- 大体量卷上 `chown -R` 的耗时没测。
- 只验证了本机（macOS）Docker；没有登录或做写操作。

#### 无效项（如实记录）

- 隔离脚本第一次执行前套了 `timeout`，macOS 没有该命令，在脚本开始前就退出（rc=127），没有碰 Docker，无副作用；去掉后重跑。
- 第一次渲染检查的 awk 范围只覆盖 `uploads-init` 到 `valkey`，没有包含 api、worker，所以又单独补查了两者展开后的 `depends_on`（见上表）。

#### 清理与提交

- 主栈与上文快照一致，见验证表。
- 本地提交，不 push。

### 第 8 轮

- 阶段：返修（修复异构验收 023 发现的 F-01、F-02）
- 执行者：Agent（本地 CLI 会话）
- 日期：2026-12-04
- 结论：F-01 已修复并实测 502→200；F-02 措辞已改准。BUG-015 状态保持「已修复待复验」，未改。建议状态转「待复验」。看板与 `docs/development-status.md` 按任务指示本轮未改，由负责人同步。

#### 说明：023 验收原文未找到

仓库内 `docs/tasks`、`docs/qa` 按 `F-01`、`F-02` 搜索无命中，没有找到 023 的验收结果文件。F-01、F-02 的内容依据任务派单里的描述，没有读到验收原文。

#### 改动（仅 `docs/ops/deploy.md`，无代码、无 compose、无 Caddyfile 改动）

**F-01：升级流程补 proxy 重建**

- 「启动与升级」在 `up -d --build` 之后新增段落，写死一种做法：`docker compose --env-file .env.prod -f compose.prod.yaml up -d --force-recreate --no-deps proxy`，后接 `ps proxy` 与 `curl --fail https://ai.example.com/`。每次升级固定执行，不要求判断 Caddyfile 是否改动。
- 说明原因：compose 的 config-hash 只含 Caddyfile 的挂载路径，不含文件内容；Caddy 不自动重载。
- 选重建而非 `caddy reload` 的理由：单文件 bind mount 在文件被新 inode 替换后，容器内读不到新内容（见下方证据）。
- 注明重建期间 80 / 443 中断数秒，证书在 `caddy_data` 卷，不受影响。

**F-02：uploads-init 措辞**

- 删除「对已正确的卷无副作用」与「首次 chown」。
- 改为：幂等，重复运行后所有权结果仍是 101:101、数据不变；但不是零副作用，`chown -R` 每次遍历整个卷，并会刷新已属 101:101 文件的 ctime（内容与 mtime 不变）；大卷每次 `up` 的耗时没有测过。

#### 升级路径验证证据

隔离项目 `beework-prodsmoke`，端口 127.0.0.1:18080 / 18443，沿用第 6、7 轮 override，镜像复用，`up -d --no-build`。旧版 Caddyfile 用 `sed` 把仓库的 `Caddyfile.local` 改回 `web:80`，放在 `/tmp/beework-prodsmoke/Caddyfile.upgrade`，通过 `CADDYFILE_PATH` 挂载；仓库文件未动。

| 步骤 | 结果 | 证据 |
|---|---|---|
| 1. 旧配置起栈 | 前端 502 | `https://localhost:18443/` 返回 502；`/health/ready` 经代理 200；proxy 内 `reverse_proxy web:80`，Caddyfile sha256 `098adf07…`，容器 ID `77b3adec…`，started `03:04:19Z`，config-hash `453c6199…` |
| 2. 用 `cp` 加 `mv` 换上新版 Caddyfile（新 inode，等同 git pull 替换文件） | 仍 502 | 宿主文件 inode 102895100→102895188，内容为 `web:8080`；运行中的 proxy 容器内 `/etc/caddy/Caddyfile` 变成 No such file or directory，Caddy 仍用已加载的旧配置，前端仍 502 |
| 3. 只跑常规 `up -d` | proxy 未被重建，仍 502 | 容器 ID、created、started、config-hash 与步骤 1 完全一致 |
| 4. 跑 deploy.md 的重建命令 | **前端 200** | 输出 `Container beework-prodsmoke-proxy-1 Recreate / Recreated / Started`；容器 ID 变为 `0df65141…`，started `03:04:37Z`；容器内 `reverse_proxy web:8080`，sha256 `0965ef04…`，与仓库 `Caddyfile.local` 一致；`/` 返回 200 并给出 index.html，`/health/ready` 200；proxy 日志无 error / refused（已排除 OCSP 提示） |

**结论：proxy 是被重建的，不是被重载的。** 步骤 3 与步骤 4 前后 config-hash 都是 `453c6199…`，说明 compose 确实不会因文件内容变化而重建，也印证了 F-01 的机制。步骤 4 只重建了 proxy，其余容器没有被动（`ps` 中 api、web、postgres 等的运行时长连续，没有重新创建）。

#### 未验证

- 步骤 4 用的是等价的包装命令：`docker compose -p beework-prodsmoke --env-file … -f compose.prod.yaml -f override.yaml up -d --force-recreate --no-deps proxy`，没有逐字运行文档里的命令（文档里没有 `-p` 与 override）。文档里的 `curl --fail https://ai.example.com/` 也没有逐字运行，实际用的是 `curl -sk https://localhost:18443/`。
- 第 3 步用的是 `up -d --no-build`，没有跑文档里的 `up -d --build`；`--build` 只影响镜像，不影响 proxy 是否重建，但未实测。
- **`caddy reload` 方案没有测，也没有采用。** 换文件后容器内文件消失，是在本机（macOS，Docker Desktop）上观察到的；Linux 主机上单文件 bind mount 换 inode 后的表现（预期是仍看到旧内容）没有实测。文档里已分平台注明。
- F-02 的 ctime 刷新行为没有在本轮实测，依据是 023 的 F-02 描述与 `chown -R` 的语义；大体量卷的耗时仍未测。
- 只验证了 linux/arm64 镜像；`Caddyfile.prod` 仍没有运行过；重建期间中断了多久没有精确测，文档写的是「数秒」。

#### 清理与主栈核对

- 冒烟项目 `down -v`（只作用于 `beework-prodsmoke`）：无残留容器、卷、网络；`docker ps -a` 无 prodsmoke、`api-run` 容器。
- 主栈与开工前快照逐项对比：容器 ID、StartedAt、重启次数、卷、网络均无差异；`docker ps` 共 8 个在跑；`curl http://127.0.0.1:5173` 返回 200。全程没有对主栈容器、卷、网络执行重启、重建或删除。
- 保留未删：镜像 `beework-prodsmoke-{api,worker,migrate}:latest`、`beework-web-prod:latest`，以及 `/tmp/beework-prodsmoke/`（含随机密钥 `env.prod`，权限 600）。
- `docs/tasks/BUGS.md` 未改，BUG-015 仍是「已修复待复验」。不 push。

### 第 8 轮验收（026）

- 阶段：验收（复验 023 的 F-01、F-02）
- 执行者：026 验收 Agent；本节由本地 CLI 会话据 `done/026-accept-round8.result` 记账
- 日期：2026-12-04
- 复验对象：本地 `task/T-124-deployment` 的 `09c1c92`
- 结论：**通过（高危清零）**
- F-01（高）：已修复。`deploy.md` 单机升级在 `up -d --build` 后要求执行 `up -d --force-recreate --no-deps proxy` 并检查 proxy 状态和前端根路径；通读未发现另一条只构建就结束的单机升级路径。第 8 轮证据链完整（旧配置 502 → 常规 `up -d` 后仍 502、容器 ID 与 config-hash 未变 → 强制重建后容器 ID `77b3adec…` 变为 `0df65141…`、前端 200），旧版与新版 Caddyfile 的 SHA-256 前缀经独立计算与记录一致。测试使用本机 override，未覆盖正式域名与 `Caddyfile.prod`，记录中已交代。
- F-02（低）：核心措辞已修复（幂等、`chown -R` 刷新 ctime、内容与 mtime 不变、大卷耗时未测）。遗留一处非阻塞措辞：「每次 `up` 都会运行」范围过宽，`up --no-deps proxy` 不会运行 `uploads-init`；本轮不改，不阻塞关单。
- R-01（信息）：记录一致。提交只改了 `deploy.md` 并追加第 8 轮记录，无记录外改动。
- 未重跑项：026 在只读沙箱中运行，`git fetch origin` 无法写入 `FETCH_HEAD`，也无法连接 Docker socket，因此容器与后端测试未重跑；结论依据提交 diff 与第 8 轮记录。全量 2143 项、定向 57 项均来自第 7 轮，第 8 轮无全量或定向回归重跑记录。
- 状态联动：BUG-015、BUG-016 据本次验收改为「已关闭」（见 `docs/tasks/BUGS.md`）。看板与 `docs/development-status.md` 本次记账未改，由负责人同步。不 push。

### 收尾（2026-12-04）

- 阶段：收尾（环境验收项转新任务）
- 执行者：本地 CLI 会话；Leo 于 2026-12-04 批准转任务、提交、合入 main、push 两个分支
- 日期：2026-12-04
- 结论：**已完成（代码与本地验证完成，环境验收转新任务）**
- 记录：
  - 第 8 轮验收（026）通过，高危清零；遗留的「每次 `up` 都会运行」措辞为非阻塞项，未改。
  - 现在做不了的环境 / 人工验收项已转入新任务 **T-185**（`docs/tasks/T-185-deployment-verification.md`，状态：待环境）：kind / k3d 的 `helm install` 冒烟、`Caddyfile.prod` 在正式域名与真实证书下运行、amd64 镜像构建、`check_prod_compose.sh` 干净环境原样复跑、单租户真实部署冒烟（计费与租户列表接口 404）、真实 DNS 下 CNAME + TXT 全流程、浏览器人工验收（需 Leo 本人）。原预计编号 T-125 已被「性能与容量验证」占用，故顺延为 T-185。
  - 验收标准第 1 条的 Helm 部分未打勾，已注明转 T-185；第 2 条（单租户 404）后端测试已覆盖，真实部署验证同样在 T-185。
  - 同步更新 `docs/development-status.md` 中 T-124 的状态，并登记 T-185 为待环境。
  - 本次只改 T-124 任务文件、新任务文件与 `docs/development-status.md`；本次只做了 git 操作（含 push），没有对任何服务做操作，未碰 Docker。
