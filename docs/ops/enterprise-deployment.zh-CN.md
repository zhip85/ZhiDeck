# ZhiDeck 企业部署手册

适用于企业内部单租户部署。平台运维负责基础设施、密钥和恢复，租户管理员负责成员授权和智能体验收，业务系统负责人负责确认业务数据与写操作权限。ERP 接入另见[对接方案](../integrations/erp-integration.zh-CN.md)。

## 1. 选型与上线前准备

| 部署方式 | 适用场景 | 运维要求 |
| --- | --- | --- |
| 单机生产 Compose | 企业试点，可接受单机维护窗口 | 规划起点为 8 核、16 GB、100 GB SSD，按压测和备份留量调整。Compose 含 PostgreSQL、Valkey、LiteLLM 和 Caddy。 |
| Kubernetes 与 Helm | 已具备集群、Ingress 和外部依赖运维能力 | 外部 PostgreSQL、Valkey、LiteLLM、S3 兼容对象存储、Vault Transit、ClamAV 按所选配置就绪。存储与数据库的高可用由目标环境提供。 |

准备独立的预发与生产域名、数据库、服务账号、密钥和存储。锁定上线 Git 提交、镜像标签与摘要。将回退版本、最近可用备份、值班人和业务验收人写入变更单。部署授权范围见[商业许可说明](../../COMMERCIAL.md)。

| 网络路径 | 准备事项 |
| --- | --- |
| 用户 → 入口 | HTTPS 443。Caddy 公网 ACME 场景还需按证书挑战方式准备 DNS 和端口 80。仅内网部署使用企业信任的证书，并验证终端信任链。 |
| 入口 → 应用 | Web 容器端口 8080，API 端口 8000。将 `/api/`、`/v1/`、`/h5/`、`/health/` 路由到 API，其余交给 Web。验收时包含会话流式响应。 |
| API / Worker → 依赖 | 仅开放到分配的 PostgreSQL、Valkey、LiteLLM 和已配置的对象存储、Vault、ClamAV、SMTP、Dify、Langfuse、ERP 适配层。限制到所需主机和端口。模型、知识和追踪分别经 LiteLLM、Dify 和 Langfuse。 |

`AUTH_SECRET`、`MODEL_CREDENTIALS_SECRET`、LiteLLM 主密钥及盐值、管理员密码、数据库密码和 KMS 凭据均独立生成，通过受控渠道注入。保留能解密旧数据的密钥和版本，轮换前在预发验证。带客户附件的环境要验证杀毒不可用时阻断上传、文件可恢复和低权限用户不可越权下载。配置见[生产部署](./deploy.zh-CN.md)、[KMS 运维](../kms-operations.md)和[可观测性](../observability.md)。

## 2. 单机生产 Compose

从已锁定的发布提交检出代码。在新部署目录首次复制 [.env.prod.example](../../.env.prod.example) 为 `.env.prod`，限制为部署账号可读，填完占位项和必填密钥。已有实例复用原项目名和卷。

```dotenv
ZHIDECK_DOMAIN=ai.example.com
CADDYFILE_PATH=./config/caddy/Caddyfile.prod
MULTI_TENANT_ENABLED=false
BILLING_ENABLED=false
SINGLE_TENANT_NAME=Example
SINGLE_TENANT_SLUG=example
BOOTSTRAP_ADMIN_EMAIL=tenant-admin@example.com
MCP_STDIO_ENABLED=false
```

示例使用公网域名和 Caddy ACME。若走企业内网证书，将 `CADDYFILE_PATH` 指向经运维审批的配置，在实际域名的站点块加载企业签发的证书与私钥并以只读方式挂载；若在企业 Ingress 或负载均衡器终止 TLS，则验证反向代理保留原始 Host 与 HTTPS 外部来源。保持平台管理员与租户管理员邮箱、密码分开。租户管理员初始密码至少 12 位并与开发默认值不同。Compose 根据 `ZHIDECK_DOMAIN` 生成 `APP_ORIGIN` 和 `PUBLIC_API_URL`，并启用安全 Cookie。试点使用本机上传卷时纳入备份与磁盘告警。启用内网 ERP 适配层前，按对接方案确认出口策略。

```bash
docker compose --env-file .env.prod -f compose.prod.yaml config --quiet
docker compose --env-file .env.prod -f compose.prod.yaml up -d --build
docker compose --env-file .env.prod -f compose.prod.yaml ps -a
docker compose --env-file .env.prod -f compose.prod.yaml logs --tail=80 migrate
curl -fsS https://ai.example.com/health/live
curl -fsS https://ai.example.com/health/ready
curl -fsS -o /dev/null -w '%{http_code}\n' https://ai.example.com/
```

首次启动时，`uploads-init` 为上传卷设置 UID/GID 101。迁移 Job 先运行 Alembic，再初始化平台管理员和固定企业租户。确认两项一次性服务退出码均为 0、API 就绪返回 200，以及 API、Worker、Web、代理和依赖服务处于预期状态。用租户管理员完成登录，并在测试数据上发布一条智能体用例验证 Worker。用平台管理员会话检查 `GET /api/v1/platform/tenants` 返回 404。用租户管理员会话和对应的 `X-Tenant-ID` 检查 `GET /api/v1/tenant/subscription` 与 `GET /api/v1/tenant/billing/usage` 返回 404。[部署开关用例](../../backend/tests/test_deployment.py)版本检查如下。

```bash
docker compose --env-file .env.prod -f compose.prod.yaml run --rm --no-deps migrate alembic current
```

## 3. Kubernetes 与 Helm

在命名空间预置拉取凭据、应用 Secret 和证书，配好 Ingress Controller 和外部依赖。从同一发布版本准备 `release-values.yaml`。设置 `config.appOrigin`、`config.publicApiUrl`、`ingress.hosts`、`ingress.tls`、镜像仓库与标签、`secrets.existingSecret` 和依赖地址。单租户用字符串 `"false"` 设置 `config.multiTenantEnabled`、`config.billingEnabled`，并配置固定租户及管理员。Secret 键、Ingress 路径及默认 S3、Vault、ClamAV 选项见[部署参考](./deploy.zh-CN.md#kubernetes-与-helm)和[Chart values](../../deploy/helm/zhideck/values.yaml)。

将以下片段并入发布值文件，替换域名、Ingress class 和现有 Secret 名称，再补齐本环境镜像及外部依赖。

```yaml
config:
  appOrigin: https://ai.example.com
  publicApiUrl: https://ai.example.com
  multiTenantEnabled: "false"
  billingEnabled: "false"
  mcpStdioEnabled: "false"
  singleTenantName: Example
  singleTenantSlug: example
  bootstrapTenantAdminEmail: tenant-admin@example.com
secrets:
  existingSecret: zhideck-secrets
ingress:
  className: nginx
  hosts:
    - host: ai.example.com
      paths:
        - {path: /, service: web}
        - {path: /api, service: api}
        - {path: /v1, service: api}
        - {path: /h5, service: api}
        - {path: /health, service: api}
  tls:
    - secretName: zhideck-tls
      hosts: [ai.example.com]
```

```bash
helm lint deploy/helm/zhideck -f release-values.yaml
helm template zhideck deploy/helm/zhideck -n zhideck -f release-values.yaml > /tmp/zhideck-rendered.yaml
```

1. 从渲染结果核对 API、Worker、Web 和 migrate 的镜像、Secret 引用、安全上下文、路由与持久化。默认 Chart 未挂载本机上传卷，多副本交付需接通 S3 兼容存储。
2. 首装时，`pre-install` 迁移 hook 早于普通资源创建。先将渲染出的应用 ConfigMap 和迁移 Job 引用的 ServiceAccount 准备在目标命名空间。若由此 Chart 管理这些资源，需带有 `app.kubernetes.io/managed-by=Helm` 标签，以及 `meta.helm.sh/release-name=zhideck`、`meta.helm.sh/release-namespace=zhideck` 注解。迁移还需要 Secret、镜像拉取权限和数据库连通。以下命令使用默认资源名，仅用于目标命名空间的新 release。先核对当前 Kubernetes context 和现有资源归属。

   ```bash
   helm template zhideck deploy/helm/zhideck -n zhideck -f release-values.yaml \
     --show-only templates/configmap.yaml --show-only templates/serviceaccount.yaml \
     > /tmp/zhideck-hook-deps.yaml
   kubectl -n zhideck apply -f /tmp/zhideck-hook-deps.yaml
   kubectl -n zhideck annotate configmap/zhideck-config serviceaccount/zhideck \
     meta.helm.sh/release-name=zhideck meta.helm.sh/release-namespace=zhideck
   ```

3. 在预发确认首装条件后，执行 `helm upgrade --install zhideck deploy/helm/zhideck -n zhideck -f release-values.yaml --wait --timeout 20m`。查看 `helm status zhideck -n zhideck` 和 `kubectl -n zhideck get deploy,pods,job,ingress`。收集迁移、Pod 就绪、Ingress TLS 与外部依赖证据。迁移 hook 成功后可自动删除，按需在执行期间收集日志。
4. 升级前，检查 `pre-upgrade` hook 会读取的现有 ConfigMap、Secret 和 ServiceAccount。依赖配置信息有变化时，先在维护窗口同步迁移用的配置并验证目标数据库，再执行升级。完整首装、滚动升级与外部依赖仍需在目标集群验收。

## 4. 升级、回退与恢复

1. 上线前暂停 ERP 写入并让已接收任务完成或进入对账清单。记录当前镜像、Helm revision 或 Compose 发布版本、Alembic 版本、卷与密钥引用。
2. 按[备份恢复手册](./backup-restore.md)验证 PostgreSQL 基础备份和 WAL 连续性，另行保护附件卷或对象存储、KMS 与配置。生产 Compose 自带 Alpine PostgreSQL，WAL-G 手册使用 Debian 镜像；要用该备份方案，应在首装前规划相容数据库，存量实例通过预演过的迁移流程切换，避免将原数据卷直接挂到另一基础镜像。历史手册的 RPO ≤ 15 分钟与 RTO ≤ 4 小时是目标值，按实际数据量演练和签收。
3. 在预发按同一版本跑迁移、就绪、权限和连续性检查。生产 Compose 更新镜像后确认迁移实际重新执行且退出码为 0。更改 Caddyfile 后用 `docker compose --env-file .env.prod -f compose.prod.yaml up -d --force-recreate --no-deps proxy` 重建代理。确认发布版本后执行表内验收。
4. 迁移失败或权限、数据校验异常时暂停入口及写入，保留日志和数据。数据库向后兼容时可恢复上一版镜像或 Helm release。涉及不兼容 schema 时按对应 revision 的已验证降级或备份恢复流程处理，把应用、数据库、附件和加密密钥恢复到可配套使用的状态。Helm 回滚自身不回退数据库。
5. 恢复后校验管理员会话、租户隔离、附件可读、任务处理和引擎同步。ERP 写入按外部业务键对账并标记未知结果，确认差异后恢复流量。

## 5. 日常巡检

| 现象 | 核查与处置 |
| --- | --- |
| 首页 200，就绪 503 | 用 `/health/ready` 区分 PostgreSQL 与 Valkey 依赖故障。查 API 和依赖日志、连接及磁盘，恢复就绪后再放量。 |
| 就绪正常，智能体任务积压 | 查 Worker 日志、任务队列和 LiteLLM 可用性，按运行 ID 串联请求。监控采集走内网 API 的 `/metrics` 并使用专用 `METRICS_TOKEN`。 |
| 附件错误 | 检查卷权限或对象存储连通、KMS 解密和 ClamAV 状态，使用预发附件复现。 |
| 目标时延或并发超预算 | 用目标数据量复测模型链路和控制面，对照[本地性能基线](./performance.md)，按业务负载确定容量与告警阈值。 |

## 6. 上线签收

| 验收项 | 通过证据 | 签收方 |
| --- | --- | --- |
| 基础设施与证书 | 域名和证书链正确，首页和就绪探针返回 200，Worker 完成一次真实任务。自定义域名场景另验 CNAME、TXT 和受信任的证书。 | 平台运维 |
| 登录与隔离 | 平台和租户管理员权限符合配置，普通用户不能改能力，跨租户访问被拒；单租户模式下禁用界面和路由一致。 | 租户管理员 |
| 数据与安全 | 已安装依赖可用，附件扫描和密钥受控，备份能在隔离环境恢复。日志无明文密钥、认证头或业务敏感字段。 | 运维、安全 |
| 模型及业务 | 使用实际启用的 LiteLLM 模型完成一轮；如启用 Dify、Langfuse 或 ERP，保存检索、追踪或 ERP 单号对账证据。 | 业务负责人、运维 |
| 回退 | 已演练中止、回退和恢复；记录真实 RPO / RTO、责任人和未完成事项。 | 发布负责人 |

仓库已有[本地生产 Compose 与双架构验证](../security/api-image-cve-assessment.zh-CN.md)。Helm 模板可渲染，真实集群、正式 DNS 和客户环境验收见 [T-185](../tasks/T-185-deployment-verification.md)。本手册列出目标环境验收项，执行记录由发布团队留档。
