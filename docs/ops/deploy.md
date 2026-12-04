# BeeWork 生产部署

本页覆盖两种正式部署方式：

- 单机 Docker Compose：一台 Linux 主机，适合首期客户或试点。
- Kubernetes / Helm：多副本、滚动升级、HPA、PDB 和 Ingress。

两种方式都支持私有化开关：关闭多租户、关闭计费、开放 MCP stdio、配置内网白名单和白标自定义域名。

## 主机准备

- 单机建议至少 8 核、16 GB 内存、100 GB SSD。
- Docker Engine 26+ 与 Docker Compose v2；Kubernetes 方式另需 Helm 3.14+。
- 正式服务器开放 TCP 80、443，域名 A / AAAA 记录指向服务器或负载均衡。
- Dify、Langfuse、SMTP、对象存储、ClamAV、LiteLLM 等外部服务按需准备；BeeWork 不把它们打包进自身。

## 单机 Compose

### 本机验证

复制环境模板并把所有 `CHANGE_ME` 替换为随机值。数据库密码需使用 URL 安全字符，并同时写入 `POSTGRES_PASSWORD` 和 `DATABASE_URL`。
模板中的 `COMPOSE_PROJECT_NAME=beework-prod` 会把生产验证栈与当前开发栈隔离。

```bash
cp .env.prod.example .env.prod
docker compose --env-file .env.prod -f compose.prod.yaml config --quiet
./scripts/check_prod_compose.sh
```

本机默认使用 Caddy 内部 CA，在 `https://localhost` 提供服务。冒烟脚本使用 `curl --insecure` 检查该本地证书。浏览器第一次打开时会提示证书不受信任，此模式仅用于本机验证。

### 正式域名

在 `.env.prod` 中设置：

```dotenv
BEEWORK_DOMAIN=ai.example.com
CADDYFILE_PATH=./config/caddy/Caddyfile.prod
```

Caddy 会通过 ACME 自动申请和续期证书。启动前确认 80、443 可从公网访问，域名已解析到服务器。不要在正式服务器使用 `Caddyfile.local`。

### 启动与升级

```bash
docker compose --env-file .env.prod -f compose.prod.yaml up -d --build
docker compose --env-file .env.prod -f compose.prod.yaml ps
curl --fail https://ai.example.com/health/ready
```

`migrate` 是一次性服务。每次启动先执行 Alembic 迁移，再幂等创建平台管理员；单租户模式下还会创建固定租户。API 和 Worker 只会在迁移成功后启动。

升级前先做备份，再拉取固定版本并重新构建：

```bash
docker compose --env-file .env.prod -f compose.prod.yaml run --rm migrate alembic current
docker compose --env-file .env.prod -f compose.prod.yaml up -d --build
```

若迁移失败，API 不会启动。保留旧镜像和数据库备份，按对应版本迁移的降级能力处理，不要直接删除数据卷。

**升级后必须让 proxy 重建（Caddyfile 可能已变）。** `up -d` 只在服务的 compose 配置或镜像变化时才重建容器；compose 的配置哈希只含 Caddyfile 的挂载路径，不含文件内容，所以 Caddyfile 内容变了，proxy 容器也不会被重建，Caddy 也不会自动重载配置。例如 web 监听端口从 80 改为 8080 后，只跑 `up -d --build`，运行中的 proxy 仍转发到旧的 `web:80`，前端页面返回 502。每次升级（拉取新版本、`up -d --build` 之后）固定再执行下面这一条，不必判断 Caddyfile 有没有改：

```bash
docker compose --env-file .env.prod -f compose.prod.yaml up -d --force-recreate --no-deps proxy
docker compose --env-file .env.prod -f compose.prod.yaml ps proxy
curl --fail https://ai.example.com/
```

这里用重建而不用 `caddy reload`：Caddyfile 是单文件 bind mount，`git pull` 等操作会用新文件（新 inode）替换旧文件，已运行的容器仍挂着旧文件，容器内的 reload 读不到新内容。实测（macOS Docker Desktop）换文件后，运行中的容器里 `/etc/caddy/Caddyfile` 直接变成不存在；Linux 主机上按 bind mount 语义通常是仍看到旧内容，这一点没有实测。重建会重新挂载，两种平台结果一致。`--no-deps` 保证只重建 proxy，不动 api、web 等。重建期间 80 / 443 会中断几秒；证书存放在 `caddy_data` 卷，不受影响。

`uploads-init` 是一次性服务（root 运行，只对 `uploads` 卷执行 `chown -R 101:101 /data/uploads` 后退出）。API、Worker 与 `migrate` 以 uid 101 运行，必须等它成功后才启动。原因：Docker 只会在首次挂载**空**卷时把镜像内的属主复制进去；曾被旧版（root 运行）镜像写入过的 `uploads` 卷仍属 root，升级后 uid 101 会写入失败（BUG-016）。该步骤幂等：每次 `up` 都会运行一遍，重复运行后所有权结果仍是 101:101，卷内数据不变，新装空卷同样适用。但它不是零副作用：`chown -R` 每次都会遍历整个卷，并会刷新已经属于 101:101 的文件的 ctime（inode 变更时间，文件内容与 mtime 不变）；如果有依赖 ctime 的备份或审计工具，需要知道这一点。卷里文件很多时每次 `up` 都会多花时间，这个耗时没有在大体量卷上测过。开发栈 `compose.yaml` 没有单独的部署章节；它的 `api`、`worker` 与生产共用 `backend/Dockerfile`，`knowledge_uploads` 卷也有同款 `uploads-init`，下次重建开发栈 api/worker 时自动生效。

## Kubernetes / Helm

Chart 位于 `deploy/helm/beework/`，包含 API、Worker、Web、迁移 Job（`pre-install` / `pre-upgrade` Hook）、Service、Ingress、HPA、PDB 和 ServiceAccount。

```bash
helm lint deploy/helm/beework --set secrets.existingSecret=beework-secrets
helm template beework deploy/helm/beework --set secrets.existingSecret=beework-secrets > /tmp/beework.yaml
helm upgrade --install beework deploy/helm/beework \
  --namespace beework --create-namespace \
  --set secrets.existingSecret=beework-secrets \
  --set config.appOrigin=https://ai.example.com \
  --set config.publicApiUrl=https://ai.example.com \
  --set ingress.hosts[0].host=ai.example.com
```

密钥不写进 `values.yaml`。先创建或由 External Secrets / Vault / sealed-secrets 注入一个 Secret，至少包含：

```text
DATABASE_URL
AUTH_SECRET
MODEL_CREDENTIALS_SECRET
LITELLM_MASTER_KEY
LITELLM_SALT_KEY
METRICS_TOKEN
BOOTSTRAP_PLATFORM_ADMIN_EMAIL
BOOTSTRAP_PLATFORM_ADMIN_PASSWORD
```

单租户安装还需在 Secret 中提供 `BOOTSTRAP_ADMIN_PASSWORD`（≥12 位，不能使用开发默认密码）；邮箱与显示名可放在 `config.bootstrapTenantAdminEmail` / `config.bootstrapTenantAdminName`，也可用 Secret 中的 `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_NAME` 覆盖。

按需再加入 `DIFY_API_KEY`、`LANGFUSE_PUBLIC_KEY`、`LANGFUSE_SECRET_KEY`、`SMTP_PASSWORD`、`S3_ACCESS_KEY`、`S3_SECRET_KEY`、`KMS_LOCAL_KEYS`、`VAULT_TOKEN`、`BOOTSTRAP_ADMIN_PASSWORD` 等。Secret 中的同名键覆盖 ConfigMap。

注意：

- 迁移 Job 会执行 `alembic upgrade head && python -m beework.bootstrap_production`。
- Worker 当前只有单进程循环；多副本会共同消费队列，适合按 CPU 水平扩容，但不要开启重复的定时任务调度以外的假设。
- 默认 Ingress 使用 nginx。自定义域名可通过 `ingress.customDomains` 追加 host；若由 cert-manager 签发证书，设置 `ingress.certManager.enabled=true` 并为每个自定义域名准备 DNS-01 或使用支持 on-demand TLS 的 Ingress Controller。
- 未在真实集群、真实域名和正式证书上验收过；合入前至少执行 `helm lint` 与 `helm template`。

## 私有化开关

环境变量在两个部署方式中含义一致：

| 变量 | 默认 | 作用 |
| --- | --- | --- |
| `MULTI_TENANT_ENABLED` | `true` | `false` 时平台租户模块、租户开通接口返回 404，并创建固定租户 |
| `BILLING_ENABLED` | `true` | `false` 时套餐、订阅和计费接口返回 404，前端隐藏计费导航 |
| `MCP_STDIO_ENABLED` | `false` | `true` 时允许租户配置本地 MCP stdio 命令；仅私有化部署开放 |
| `SINGLE_TENANT_NAME` / `SINGLE_TENANT_SLUG` | `BeeWork` / `default` | 固定租户名称与 slug |
| `INTERNAL_NETWORK_ALLOWLIST` | 空 | 逗号分隔 CIDR；工具与 LDAP 可访问的显式内网地址 |
| `CUSTOM_DOMAIN_TARGET` | 空 | 租户自定义域名 CNAME 指向的主机，用于 DNS 验证 |

单租户模式使用 `BOOTSTRAP_ADMIN_*` 作为固定租户管理员。非 development 环境下 `BOOTSTRAP_ADMIN_PASSWORD` 必须至少 12 位且不能是开发默认密码。固定租户使用 `enterprise` 套餐，配额全部设为无限制，不产生计费。

```dotenv
MULTI_TENANT_ENABLED=false
BILLING_ENABLED=false
SINGLE_TENANT_NAME=Example Group
SINGLE_TENANT_SLUG=example
BOOTSTRAP_ADMIN_EMAIL=owner@example.com
BOOTSTRAP_ADMIN_PASSWORD=<强密码>
```

关闭多租户后，`/api/v1/platform/tenants*` 与租户开通接口返回 404；关闭计费后，`/api/v1/platform/plans*`、`/api/v1/tenant/subscription` 和 `/api/v1/tenant/billing/usage` 返回 404。其余业务接口不变。

MCP stdio 的启动命令由 Worker 以无 shell 方式执行，编辑 MCP 连接的人本就拥有 Worker 权限，因此只应在私有化部署开启。SaaS 部署保持 `MCP_STDIO_ENABLED=false`。

`INTERNAL_NETWORK_ALLOWLIST` 只放明确的内网网段，例如 `10.20.0.0/16,192.168.10.0/24`；它不会关闭 https 校验，也不会允许任意内网地址。不要配置 `0.0.0.0/0`。

## 自定义域名（白标）

1. 在 `.env.prod` / Helm values 中设置 `CUSTOM_DOMAIN_TARGET=console.example.com`，并让该主机解析到部署入口。
2. 租户管理员在“设置 → 自定义域名”填写自己的域名。绑定状态为“待验证”。
3. 租户把该域名 CNAME 到 `CUSTOM_DOMAIN_TARGET`，点击“验证 DNS”。服务端比较解析地址，一致后状态变为“已启用”。
4. 入口网关只为“已启用”的绑定签发证书。Compose 使用 Caddy on-demand TLS，ask 地址为 `/api/v1/public/custom-domain/ask`；Kubernetes 使用支持 on-demand TLS 的 Ingress Controller 或 cert-manager 的 DNS-01。

自定义域名依赖套餐或加购中的 `custom_domain` 权益；标准版调用会返回 `plan.feature_locked`。一个租户只能绑定一个域名，同一域名不能被多个租户占用。

## 数据与密钥

- `postgres_data` 保存 BeeWork 与 LiteLLM 数据。
- `valkey_data` 保存 Valkey AOF。
- `uploads` 保存单机模式上传文件。多主机部署前切换为 S3 兼容对象存储。Compose 部署的属主由 `uploads-init` 保证为 101:101；Helm Chart 目前没有为 `/data/uploads` 声明任何卷，使用本地对象存储时该目录是 Pod 内的临时层（不跨副本、不随 Pod 重建保留），所以生产 Helm 部署应使用 `OBJECT_STORE=s3`。若后续给 Chart 加 PVC，`podSecurityContext.fsGroup: 101` 会让 kubelet 在挂载时修正属主（不支持 fsGroup 的卷类型才需要 initContainer）。
- `caddy_data` 保存证书和 Caddy 状态。
- `AUTH_SECRET`、`MODEL_CREDENTIALS_SECRET`、`LITELLM_SALT_KEY` 必须长期稳定并纳入安全备份。丢失后已有会话、模型凭证或 LiteLLM 凭证可能无法继续使用。
- `.env.prod` 不提交 Git。生产环境应进一步迁移到云密钥管理或受控的 secrets 文件。

## 当前边界

- 单机 Compose 已做本机冒烟；尚未在真实服务器和正式域名上运行。
- Helm Chart 已通过 `helm lint` 与 `helm template`，尚未在 kind/k3d 或真实集群安装验收。
- 自定义域名 DNS 验证和 Caddy ask 已在服务端实现并测试；真实证书签发取决于入口网关和 DNS 环境。
- 本地磁盘对象存储适合单机试点。正式客户数据上线前还需完成真实对象存储、KMS、病毒扫描和生产级备份恢复演练。
