# ZhiDeck production deployment

[简体中文](./deploy.zh-CN.md)

Use single-host Docker Compose for a pilot or a deployment on one Linux host. The Helm chart defines multiple replicas, rolling upgrades, an HPA, a PDB, and Ingress. See the first-install prerequisites below. Both options support single-tenant configuration, disabling billing, local MCP stdio, an internal network allowlist, and custom tenant domains.

For a local development installation, see the [quick-start guide](../quick-start.md).

## Host preparation

- For a single host, provision at least 8 CPU cores, 16 GB RAM, and 100 GB of SSD storage.
- Install Docker Engine and Docker Compose v2 for the single-host setup. The documented baseline is Engine 26 or newer. For Kubernetes, use Helm 3.14 or newer.
- Open TCP ports 80 and 443 on the production host. Point the domain's A or AAAA record to the host or load balancer.
- Provision Dify, Langfuse, SMTP, object storage, and ClamAV as needed. Configure LiteLLM according to your deployment. The Compose stack provides a local LiteLLM service.

## Single-host Compose

### Verify locally

Copy the production template and replace every `CHANGE_ME` with a randomly generated value. Use a URL-safe database password and set it in both `POSTGRES_PASSWORD` and `DATABASE_URL`. The template's `COMPOSE_PROJECT_NAME=beework-prod` gives the production validation stack its own project. Development and production also use separate Web image tags. The smoke script uses its own disposable project and image names. It requires a local Linux Docker engine and checks the [15 GiB free-space requirement](./test-stacks.md) before starting. It removes its stack, volumes, and local image tags on exit.

```bash
cp .env.prod.example .env.prod
docker compose --env-file .env.prod -f compose.prod.yaml config --quiet
./scripts/check_prod_compose.sh
```

Local validation serves `https://localhost` using Caddy's internal CA. The smoke script uses `curl --insecure` for the local certificate. A browser may show a certificate trust warning. Use a trusted certificate for production.

### Configure the production domain

Set your production hostname and Caddy configuration in `.env.prod`.

```dotenv
ZHIDECK_DOMAIN=ai.example.com
CADDYFILE_PATH=./config/caddy/Caddyfile.prod
```

Caddy obtains and renews certificates with ACME. Before starting, confirm the domain resolves to the host and ports 80 and 443 are publicly reachable. The proxy forwards `/api/*`, `/v1/*`, `/h5/*`, and `/health/*` to API port 8000 and the remaining paths to Web port 8080. For a Workbench device endpoint, configure `ZHIDECK_DEVICE_DOMAIN` and a shared `DEVICE_PROXY_TOKEN` for the proxy and API. The device host requires a client certificate, and the API checks the certificate against the tenant CA.

### Start and upgrade

```bash
docker compose --env-file .env.prod -f compose.prod.yaml up -d --build
docker compose --env-file .env.prod -f compose.prod.yaml ps
curl --fail https://ai.example.com/health/ready
```

The one-time `migrate` service runs Alembic and idempotently provisions the platform administrator. In single-tenant mode, it also provisions the configured tenant. API and Worker start after migration succeeds.

Before upgrading, keep the previous images and a database backup. Check the current migration revision before checking out the target version and rebuilding.

```bash
docker compose --env-file .env.prod -f compose.prod.yaml run --rm migrate alembic current
docker compose --env-file .env.prod -f compose.prod.yaml up -d --build
```

If a migration fails, the API stays stopped. Follow the affected revision's downgrade or restore procedure and retain the database volumes.

**Recreate the proxy after every upgrade.** Compose tracks the Caddyfile mount path in its configuration hash. A content change alone leaves the existing container and its configuration in place. For example, a proxy still forwarding to `web:80` returns 502 after Web moves to port 8080.

```bash
docker compose --env-file .env.prod -f compose.prod.yaml up -d --force-recreate --no-deps proxy
docker compose --env-file .env.prod -f compose.prod.yaml ps proxy
curl --fail https://ai.example.com/
```

Recreating the container mounts the current Caddyfile. Git can replace the file's inode, which can leave the original mount stale. In a Docker Desktop test on macOS, the mounted file disappeared from the running container after replacement. On Linux, normal bind-mount semantics suggest the old contents may remain visible, a case still to be verified. `--no-deps` limits recreation to the proxy. Expect a few seconds of downtime on ports 80 and 443. Certificates persist in `caddy_data`.

The one-time `uploads-init` service runs as root and runs `chown -R 101:101 /data/uploads` in the `uploads` volume. The API, Worker, and migration run as UID 101 and wait for that step to succeed. Docker copies image ownership when it first mounts an empty volume. The initializer also fixes volumes written by older root-based images (BUG-016). It traverses the entire volume at each startup and can refresh inode change times (ctime), including for files that already belong to 101:101. File contents and modification times (mtime) are preserved. Account for this if backups or audits depend on ctime. Startup cost on large volumes has yet to be measured. Development uses the same pattern for its `knowledge_uploads` volume.

### Environment variable aliases

| Current name | Legacy fallback | Used by |
|---|---|---|
| `ZHIDECK_DOMAIN` | `BEEWORK_DOMAIN` | Production Compose application URLs and Caddy console hostname |
| `ZHIDECK_DEVICE_DOMAIN` | `BEEWORK_DEVICE_DOMAIN` | Production Compose and Caddy device mTLS hostname |
| `ZHIDECK_API` | `BEEWORK_API` | E2E scripts and QA seed script, via their process environment |
| `ZHIDECK_DROP_FLOW_CANVAS` | `BEEWORK_DROP_FLOW_CANVAS` | Alembic revision `0051`, via Compose or its process environment |
| `ZHIDECK_WORKBENCH_DATA_DIR` | `BEEWORK_WORKBENCH_DATA_DIR` | Workbench data directory override, via its process environment |

Existing env files can retain their legacy names. The domain and API URL settings use the first nonempty value, preferring the current name. For the migration confirmation and Workbench override, the current name takes precedence whenever it is set. An empty migration confirmation disables it even when the legacy name is set to `1`. Only set the confirmation to `1` after exporting any legacy canvases you need to keep. The released migration otherwise refuses to remove live canvases. Docker Compose supplies both domain spellings to custom Caddyfiles mounted during an upgrade.

## Kubernetes and Helm

The chart at `deploy/helm/zhideck/` contains the API, Worker, Web, migration Job, Services, Ingress, HPA, PDB, and ServiceAccount. Bring your own PostgreSQL, Valkey, LiteLLM, and the services required by your configuration. The chart defaults to S3-compatible storage, Vault Transit, and ClamAV with blocking if the scanner is unavailable. Configure their endpoints and credentials before deploying.

The migration Job is a `pre-install` and `pre-upgrade` hook. It references the release ConfigMap and ServiceAccount, which are regular chart resources. A clean install requires those dependencies to exist before the hook runs. During an upgrade the hook sees the ConfigMap already in the namespace, so check which database and bootstrap settings it will use before running the migration. Chart rendering verifies the manifests. First installation and rolling upgrades still need verification on the target cluster. See the [Helm hook lifecycle](https://helm.sh/docs/topics/charts_hooks/#hooks-and-the-release-lifecycle).

The examples use `zhideck` for the release name and namespace. For an upgrade, use your existing release name and namespace. If a release used the previous chart name to derive resource names or selectors, set `nameOverride=beework` to retain them. Carry forward the existing `fullnameOverride`, if set, along with `secrets.existingSecret`, `ingress.tls`, and `config.vaultTransitKey` so the release continues to use its current credentials, certificate, and encryption key.

The default image repositories are `ghcr.io/zhip85/zhideck-api`, `ghcr.io/zhip85/zhideck-worker`, and `ghcr.io/zhip85/zhideck-web`, all initially tagged `0.1.0`. After CI passes on the commit to deploy, maintainers can run **Actions → Publish Helm images → Run workflow → main**. The workflow uses the repositories and tags from the chart on that commit, publishes Linux amd64 production images, and verifies the three registry manifests. Update the chart tags before publishing a new version so that existing deployments can continue to use their original tags.

For private GHCR packages, create a registry pull Secret in the release namespace with a credential that can read all three packages. For example, pass `--set 'global.imagePullSecrets[0].name=ghcr-pull'` if the Secret is named `ghcr-pull`. If you deploy from another registry, set the `images.*.repository` and `images.*.tag` values to images available to the cluster.

Prepare the release namespace and Secret first. In your release values file, set `config.appOrigin`, `config.publicApiUrl`, `ingress.hosts`, and `ingress.tls` for the actual domains and certificate Secret. Replace the default wildcard or omit it if your deployment does not use one. Retain the routes for `/`, `/api`, `/v1`, `/h5`, and `/health` on each host that serves the console. Review the rendered hostnames and the migration Job's references before running an upgrade.

```bash
helm lint deploy/helm/zhideck -f release-values.yaml
helm template zhideck deploy/helm/zhideck --namespace zhideck -f release-values.yaml > /tmp/zhideck.yaml
# Existing release with its hook dependencies and Secret already provisioned
helm upgrade zhideck deploy/helm/zhideck --namespace zhideck -f release-values.yaml
```

Create the application Secret in the release namespace, or provision it with External Secrets, Vault, or Sealed Secrets. The Secret must include the keys below.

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

For a single-tenant release, include `BOOTSTRAP_ADMIN_PASSWORD` with at least 12 characters and a value distinct from the development default. Set the tenant administrator email and display name in `config.bootstrapTenantAdminEmail` and `config.bootstrapTenantAdminName`, or override them with `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_NAME` in the Secret.

Add integration credentials as needed, such as `DIFY_API_KEY`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `SMTP_PASSWORD`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `KMS_LOCAL_KEYS`, and `VAULT_TOKEN`. Secret keys take precedence over matching ConfigMap keys. Keep credential values out of `values.yaml`.

- The migration Job runs `alembic upgrade head && python -m zhideck.bootstrap_production`.
- Each Worker replica runs a single process loop. Replicas consume from the shared queue and can scale horizontally on CPU. Preserve the scheduler's existing coordination when adding replicas.
- The default Ingress class is nginx. Add tenant hosts through `ingress.customDomains` and list their certificate Secrets in `ingress.tls`. If cert-manager issues the certificates, set `ingress.certManager.enabled=true` and configure the issuer and challenge method for the hostnames.
- Run `helm lint` and `helm template` before merging chart changes. See [validation status](#validation-status) for verified environments.

## Self-hosted deployment settings

For Compose, set the variables below in `.env.prod`. For Helm, use the corresponding entries under `config` in the [chart values](../../deploy/helm/zhideck/values.yaml).

| Variable | Default | Effect |
|---|---|---|
| `MULTI_TENANT_ENABLED` | `true` | Set to `false` to provision a fixed tenant and disable platform tenant management and onboarding endpoints. |
| `BILLING_ENABLED` | `true` | Set to `false` to disable plan, subscription, and billing endpoints and hide billing navigation. |
| `MCP_STDIO_ENABLED` | `false` | Allows tenant-configured local MCP stdio commands when enabled for a self-hosted deployment. |
| `SINGLE_TENANT_NAME` / `SINGLE_TENANT_SLUG` | See [production template](../../.env.prod.example) / `default` | Display name and slug of the fixed tenant. |
| `INTERNAL_NETWORK_ALLOWLIST` | Empty | Comma-separated private CIDR ranges explicitly reachable by tools and LDAP. |
| `CUSTOM_DOMAIN_TARGET` | Empty | CNAME target used to verify tenant domains. |

Single-tenant mode uses `BOOTSTRAP_ADMIN_*` for the fixed tenant administrator. Outside development, use a password of at least 12 characters that differs from the development default. The fixed tenant has the `enterprise` plan, unlimited quotas, and no billing.

```dotenv
MULTI_TENANT_ENABLED=false
BILLING_ENABLED=false
SINGLE_TENANT_NAME=Example Group
SINGLE_TENANT_SLUG=example
BOOTSTRAP_ADMIN_EMAIL=owner@example.com
BOOTSTRAP_ADMIN_PASSWORD=<strong-password>
```

Disabling multi-tenancy makes `/api/v1/platform/tenants*` and tenant provisioning endpoints return 404. Disabling billing makes `/api/v1/platform/plans*`, `/api/v1/tenant/subscription`, and `/api/v1/tenant/billing/usage` return 404.

The Worker starts MCP stdio commands directly without a shell. Editors of MCP connections can therefore run commands with Worker permissions. Enable this feature only for trusted self-hosted deployments and keep `MCP_STDIO_ENABLED=false` for SaaS deployments. See the [license](../../LICENSE) for authorization to offer an external multi-tenant service.

Allow only the internal ranges your integration needs, such as `10.20.0.0/16,192.168.10.0/24`. HTTPS validation still applies. Keep unrestricted ranges such as `0.0.0.0/0` out of the allowlist.

## Custom tenant domains

1. Set `CUSTOM_DOMAIN_TARGET=console.example.com` for Compose or `config.customDomainTarget=console.example.com` for Helm. Point that hostname to the deployment entry point.
2. In the tenant console, add the domain under Settings → Custom Domains. The binding starts pending verification.
3. Create a CNAME from the tenant domain to `CUSTOM_DOMAIN_TARGET` and select Verify DNS. A matching DNS resolution enables the binding.
4. Issue certificates for enabled bindings only. Compose uses Caddy on-demand TLS with the ask endpoint `/api/v1/public/custom-domain/ask`. On Kubernetes, configure the certificate through your Ingress controller or cert-manager and add the domain and certificate Secret to `ingress.tls`. Use DNS-01 for wildcard certificates.

The plan or an add-on must include the `custom_domain` entitlement. Requests without the entitlement return `plan.feature_locked`. Each tenant can bind one domain, and a domain can belong to one tenant only.

## Data and secrets

- `postgres_data` stores ZhiDeck and LiteLLM data. `valkey_data` stores the Valkey AOF. `caddy_data` stores certificates and Caddy state.
- `uploads` stores files in single-host Compose. Use S3-compatible object storage for multi-host deployments. Helm has no volume mounted at `/data/uploads` by default, so the local filesystem is ephemeral and private to each Pod. For production Helm deployments, use `config.objectStore=s3`, which sets `OBJECT_STORE=s3`. If adding a persistent volume later, `podSecurityContext.fsGroup: 101` lets supported volumes receive the appropriate group ownership. Volume types without fsGroup support require an init container.
- Use `ENVIRONMENT=production`, a random `AUTH_SECRET` of at least 32 characters, an independent `MODEL_CREDENTIALS_SECRET`, the actual frontend origin in `APP_ORIGIN`, and `AUTH_COOKIE_SECURE=true`. Provision production administrator credentials through a secure channel.
- Keep `AUTH_SECRET`, `MODEL_CREDENTIALS_SECRET`, and `LITELLM_SALT_KEY` stable and back them up securely. Losing these values can invalidate sessions or make model and LiteLLM credentials unreadable. Store production secrets in a secret manager or controlled secret files. Keep `.env.prod` out of Git.

See [backup and restore](./backup-restore.md), [KMS operations](../kms-operations.md), and [observability](../observability.md).

## Validation status

- Single-host Compose has passed local smoke tests. Validation on a production host with a real domain and certificate remains open.
- The Helm chart has passed `helm lint` and `helm template`. Installation verification in kind, k3d, or a real cluster remains open.
- Tenant DNS verification and the Caddy ask handler have server-side tests. Certificate issuance depends on the live gateway and DNS configuration.
- Before onboarding production customer data, verify object storage, KMS, malware scanning, and production-grade backup and recovery in the target environment.

Copyright (c) 2026 LiZhi
