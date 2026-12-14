# ZhiDeck 生产部署

[English](./deploy.md) · [企业部署手册](./enterprise-deployment.zh-CN.md)

单机试点使用 Docker Compose。Helm Chart 提供 API、Worker 和 Web 的多副本、滚动更新、HPA、PDB 和 Ingress 定义。集群部署前请核对下面的迁移前置条件。本地开发见[快速开始指南](../quick-start.md)。

## 单机 Compose

建议至少 8 核 CPU、16 GB 内存、100 GB SSD。生产主机安装 Docker Engine 26 或更新版本与 Docker Compose v2，开放 80 和 443 端口，并将域名解析到主机或负载均衡器。Compose 自带 PostgreSQL、Valkey 和 LiteLLM。按需接入 Dify、Langfuse、SMTP、对象存储及 ClamAV。

从仓库根目录复制生产配置模板，将每个 `CHANGE_ME` 替换为独立的实际值，并在 `POSTGRES_PASSWORD` 和 `DATABASE_URL` 中使用同一份 URL 安全的数据库密码。模板使用独立的 `beework-prod` 项目名。请勿把实际配置提交到 Git。

```bash
cp .env.prod.example .env.prod
# 编辑 .env.prod 后验证配置
docker compose --env-file .env.prod -f compose.prod.yaml config --quiet
./scripts/check_prod_compose.sh
```

冒烟脚本在独立项目中验证 `https://localhost`，使用 Caddy 内部 CA。脚本要求本机 Linux Docker 引擎，启动前执行[至少 15 GiB 的空间预检](./test-stacks.md)，退出时清理该项目的容器、卷与镜像标签。生产使用受信任的证书。

正式域名设置示例。

```dotenv
ZHIDECK_DOMAIN=ai.example.com
CADDYFILE_PATH=./config/caddy/Caddyfile.prod
```

域名解析生效且 80、443 可达后，Caddy 可通过 ACME 申请和续期证书。它把 `/api/*`、`/v1/*`、`/h5/*` 和 `/health/*` 转发到 API 的 8000 端口，其余请求转发到 Web 的 8080 端口。部署 Workbench 设备入口时，另配 `ZHIDECK_DEVICE_DOMAIN` 以及代理和 API 共用的 `DEVICE_PROXY_TOKEN`。设备域要求客户端提供证书，由 API 按租户 CA 验证。

```bash
docker compose --env-file .env.prod -f compose.prod.yaml up -d --build
docker compose --env-file .env.prod -f compose.prod.yaml ps
curl --fail https://ai.example.com/health/ready
```

`migrate` 服务先运行 Alembic，再幂等初始化平台管理员。单租户模式还会初始化指定租户。API 与 Worker 等待迁移成功。升级前保留旧镜像和数据库备份，用下面的命令确认当前迁移版本。

```bash
docker compose --env-file .env.prod -f compose.prod.yaml run --rm migrate alembic current
```

更新镜像后强制重建代理容器，让 Caddy 重新挂载当前 Caddyfile。仅修改文件内容时，Compose 可能保留旧容器。升级期间代理会有短暂中断，证书保留在 `caddy_data`。如果迁移失败，按对应 revision 的降级或恢复流程处理并保留卷。

```bash
docker compose --env-file .env.prod -f compose.prod.yaml up -d --force-recreate --no-deps proxy
curl --fail https://ai.example.com/
```

一次性 `uploads-init` 会递归设置上传卷属主为 UID/GID 101。遍历可能刷新 ctime，大卷耗时待测。旧变量 `BEEWORK_DOMAIN`、`BEEWORK_DEVICE_DOMAIN` 等兼容关系及旧流程画布清理确认项见[变量别名表](./deploy.md#environment-variable-aliases)。

## Kubernetes 与 Helm

准备 Helm 3.14 或更新版本，以及 PostgreSQL、Valkey、LiteLLM。Chart 默认启用 S3 兼容存储、Vault Transit 和 ClamAV，扫描器不可用时阻止上传。按所选配置提供真实服务地址和凭证。[Chart values](../../deploy/helm/zhideck/values.yaml)。

Chart 默认引用 GHCR 的 `zhideck-api`、`zhideck-worker` 和 `zhideck-web` 镜像，标签均为 `0.1.0`。维护者可在仓库 Actions 的 **Publish Helm images** 工作流从 `main` 发布 Linux amd64 镜像。按集群身份核验三份镜像均可拉取。私有仓库通过 `global.imagePullSecrets` 引用同命名空间的拉取 Secret。使用其他仓库时覆盖 `images.*.repository` 和 `images.*.tag`。

提前创建命名空间和 `secrets.existingSecret` 指向的 Secret。必填键为 `DATABASE_URL`、`AUTH_SECRET`、`MODEL_CREDENTIALS_SECRET`、`LITELLM_MASTER_KEY`、`LITELLM_SALT_KEY`、`METRICS_TOKEN`、`BOOTSTRAP_PLATFORM_ADMIN_EMAIL` 和 `BOOTSTRAP_PLATFORM_ADMIN_PASSWORD`。单租户模式另需与开发默认值不同、至少 12 位的 `BOOTSTRAP_ADMIN_PASSWORD`。租户管理员的邮箱和显示名可通过 Chart 的 `config.bootstrapTenantAdminEmail`、`config.bootstrapTenantAdminName` 或 Secret 的同义环境变量设置。

在部署值文件中填写实际域名的 `config.appOrigin`、`config.publicApiUrl`、`ingress.hosts` 和证书对应的 `ingress.tls`。保留 `/`、`/api`、`/v1`、`/h5`、`/health` 路由。按需替换或移除默认通配域名。现有部署继续使用原 release 名称、命名空间、资源名覆盖、Secret 和 Vault Transit 密钥。

`migrate` Job 是 `pre-install` 和 `pre-upgrade` hook，引用普通 Chart 资源 ConfigMap 和 ServiceAccount。首次安装须在 hook 执行前准备这两个依赖。升级时 hook 会读取命名空间中现有的 ConfigMap，先确认数据库和初始化配置。首次安装和滚动升级仍需在目标集群验证。见 [Helm hook 生命周期](https://helm.sh/docs/topics/charts_hooks/#hooks-and-the-release-lifecycle)。

```bash
helm lint deploy/helm/zhideck -f release-values.yaml
helm template zhideck deploy/helm/zhideck --namespace zhideck -f release-values.yaml > /tmp/zhideck.yaml
# 已有 release，且 hook 所需资源已就绪
helm upgrade zhideck deploy/helm/zhideck --namespace zhideck -f release-values.yaml
```

## 私有化、自定义域名与数据

- Compose 用 `MULTI_TENANT_ENABLED=false` 初始化固定租户并关闭平台租户管理入口，用 `BILLING_ENABLED=false` 关闭套餐及计费入口。Helm 对应 `config.multiTenantEnabled` 和 `config.billingEnabled`。固定租户使用 `SINGLE_TENANT_*` 和 `BOOTSTRAP_ADMIN_*`。完整开关见[私有化配置](./deploy.md#self-hosted-deployment-settings)。
- MCP stdio 可直接以 Worker 权限启动命令。仅在信任 MCP 编辑者的自托管部署启用。内网白名单只配置集成需要的具体 CIDR。
- 自定义域名在租户控制台绑定，并验证 CNAME 指向 `CUSTOM_DOMAIN_TARGET`。开通需要 `custom_domain` 套餐权益。Compose 由 Caddy 通过后端 ask 接口检查是否允许按需签发。Kubernetes 在 Ingress 配置域名与证书 Secret，通配证书使用 DNS-01。
- Compose 的 `postgres_data` 存放 PostgreSQL 数据，`valkey_data` 存 AOF，`uploads` 存上传文件。Helm 默认不为 `/data/uploads` 挂载数据卷，多主机生产部署使用 S3 兼容存储，并在接入客户数据前验证存储、KMS、杀毒和恢复。
- 生产使用 `ENVIRONMENT=production`、至少 32 位随机的 `AUTH_SECRET`、独立的 `MODEL_CREDENTIALS_SECRET`、正确的 `APP_ORIGIN` 和 `AUTH_COOKIE_SECURE=true`。稳定保存认证、模型加密及 LiteLLM 盐值。见[备份恢复](./backup-restore.md)、[KMS 运维](../kms-operations.md)及[可观测性](../observability.md)。

单机 Compose 有本地冒烟记录。真实域名证书、目标 Kubernetes 集群及生产级恢复仍需在发布环境验证。场景包编写见[场景包开发指南](../scene-pack-guide.zh-CN.md)。
