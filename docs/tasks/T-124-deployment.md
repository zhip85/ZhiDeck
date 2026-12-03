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
