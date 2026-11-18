# BeeWork 单机生产部署

本页用于一台 Linux 主机上的首期部署，也可以在开发电脑上先验证完整的生产启动路径。Kubernetes / Helm、单租户私有化开关和自定义域名管理将在 T-124 后续切片补充。

## 主机准备

- 64 位 Linux，建议至少 8 核、16 GB 内存、100 GB SSD。
- Docker Engine 26+ 与 Docker Compose v2。
- 正式服务器开放 TCP 80、443，域名 A / AAAA 记录指向服务器。
- Dify、Langfuse、SMTP 等外部服务按需准备。第三方引擎不打包进 BeeWork。

## 本机验证

复制环境模板并把所有 `CHANGE_ME` 替换为随机值。数据库密码需使用 URL 安全字符，并同时写入 `POSTGRES_PASSWORD` 和 `DATABASE_URL`。
模板中的 `COMPOSE_PROJECT_NAME=beework-prod` 会把生产验证栈与当前开发栈隔离。

```bash
cp .env.prod.example .env.prod
docker compose --env-file .env.prod -f compose.prod.yaml config --quiet
./scripts/check_prod_compose.sh
```

本机默认使用 Caddy 内部 CA，在 `https://localhost` 提供服务。冒烟脚本使用 `curl --insecure` 检查该本地证书。浏览器第一次打开时会提示证书不受信任，此模式仅用于本机验证。

## 正式域名

在 `.env.prod` 中设置：

```dotenv
BEEWORK_DOMAIN=ai.example.com
CADDYFILE_PATH=./config/caddy/Caddyfile.prod
```

Caddy 会通过 ACME 自动申请和续期证书。启动前确认 80、443 可从公网访问，域名已解析到服务器。不要在正式服务器使用 `Caddyfile.local`。

## 启动与升级

```bash
docker compose --env-file .env.prod -f compose.prod.yaml up -d --build
docker compose --env-file .env.prod -f compose.prod.yaml ps
curl --fail https://ai.example.com/health/ready
```

`migrate` 是一次性服务。每次启动先执行 Alembic 迁移，再幂等创建首个平台管理员。已有管理员不会被改密码。API 和 Worker 只会在迁移成功后启动。

升级前先做备份，再拉取固定版本并重新构建：

```bash
docker compose --env-file .env.prod -f compose.prod.yaml run --rm migrate alembic current
docker compose --env-file .env.prod -f compose.prod.yaml up -d --build
```

若迁移失败，API 不会启动。保留旧镜像和数据库备份，按对应版本迁移的降级能力处理，不要直接删除数据卷。

## 数据与密钥

- `postgres_data` 保存 BeeWork 与 LiteLLM 数据。
- `valkey_data` 保存 Valkey AOF。
- `uploads` 保存单机模式上传文件。多主机部署前切换为 S3 兼容对象存储。
- `caddy_data` 保存证书和 Caddy 状态。
- `AUTH_SECRET`、`MODEL_CREDENTIALS_SECRET`、`LITELLM_SALT_KEY` 必须长期稳定并纳入安全备份。丢失后已有会话、模型凭证或 LiteLLM 凭证可能无法继续使用。
- `.env.prod` 不提交 Git。生产环境应进一步迁移到云密钥管理或受控的 secrets 文件。

## 当前边界

- 本切片验证单机 Compose，尚未在真实服务器和正式域名上运行。
- Helm、HPA、PDB、自定义域名证书流程和单租户私有化开关仍待开发。
- 本地磁盘对象存储适合单机试点。正式客户数据上线前还需完成真实对象存储、KMS、病毒扫描和生产级备份恢复演练。
