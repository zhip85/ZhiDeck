# ZhiDeck quick start

## Start the development stack

Install Git, Docker Desktop, and the Docker Compose plugin. Clone and start ZhiDeck from a terminal.

```bash
git clone https://github.com/zhip85/ZhiDeck.git
cd ZhiDeck
cp .env.example .env
docker compose up --build -d
docker compose ps
```

The template contains local development settings. If you change the PostgreSQL password, use the same password in `POSTGRES_PASSWORD` and `DATABASE_URL`. If Docker cannot reach the default Python package index, set `PIP_INDEX_URL` in `.env` to a reachable mirror and retry the build.

The seven long-running services are `web`, `api`, `worker`, `postgres`, `valkey`, `litellm`, and `mailpit`. LiteLLM may still be `starting` when Compose returns. Wait for API, PostgreSQL, Valkey, LiteLLM, and Mailpit to report `healthy` and for Web and Worker to be running. Use `docker compose ps -a` to confirm that both one-time services exited with code 0. `uploads-init` sets permissions on the uploads volume, and `litellm-db-init` creates the LiteLLM database.

| Host address | Service |
|---|---|
| <http://localhost:5173/> | Workspace and platform sign-in |
| <http://localhost:5173/portal> | Employee AI portal |
| <http://localhost:8000/docs> | API reference |
| `127.0.0.1:5432` | PostgreSQL |
| `127.0.0.1:6379` | Valkey |
| <http://localhost:4000/> | LiteLLM gateway |
| <http://localhost:8025/> | Mailpit inbox |

To run a second stack on the same machine, use a distinct Compose project name and distinct volumes. Use a Compose override to replace conflicting host port mappings and give Web a separate image tag. If you change the Web port, set the API's `APP_ORIGIN` to the new frontend origin.

## Verify readiness

```bash
curl -fsS -o /dev/null -w 'Web HTTP %{http_code}\n' http://localhost:5173/
curl -fsS http://localhost:8000/health/ready
```

The first command should print `Web HTTP 200`. The API should return JSON containing `"status":"ok"`. These checks verify local startup. Model inference, knowledge retrieval, and tracing require the corresponding integrations.

## Sign in

On first startup, the API runs Alembic migrations and seeds separate local development accounts. For the tenant workspace, use `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` from [the environment template](../.env.example). For the platform console, use `BOOTSTRAP_PLATFORM_ADMIN_EMAIL` and `BOOTSTRAP_PLATFORM_ADMIN_PASSWORD`. The separate platform reviewer used for dual approval is defined under `bootstrap_platform_reviewer_*` in [the backend settings](../backend/src/zhideck/config.py).

Tenant and platform administrators sign in through their respective entry points. Platform administrators have no tenant membership by default. The tenant provisioning flow creates a separate first tenant administrator.

Set `HELP_CENTER_URL` to link the workspace and platform console to a help center. Use an HTTP or HTTPS URL without embedded credentials and restart the API after changing the setting.

## Optional development services

| Compose profile | Service |
|---|---|
| `pii` | Presidio Analyzer for PII detection |
| `clamav` | ClamAV for upload scanning |
| `observability` | Prometheus and Grafana. Grafana is at <http://localhost:3001/>. |
| `fake-ragflow` | Local RAGFlow test double |

For example, run `docker compose --profile observability up -d` to start observability. Local upload scanning is off by default and uploads are marked `skipped`. To enable it, run `DEV_MALWARE_SCANNER=clamav docker compose --profile clamav up -d clamav api worker` and reserve about 1 GB of memory for the ClamAV signature database.

## Connect external engines

| Engine | Development configuration |
|---|---|
| LiteLLM | Compose starts the gateway and its database. Configure gateway access with `LITELLM_BASE_URL`, `LITELLM_MASTER_KEY`, and `LITELLM_SALT_KEY`. Add a model and a valid provider credential in the platform model catalog to make a real inference call. |
| Dify | Set `KNOWLEDGE_ENGINE=dify`, `DIFY_BASE_URL`, and `DIFY_API_KEY`. For Dify Cloud, use `https://api.dify.ai/v1` and a workspace Knowledge Base API key. |
| RAGFlow | For the optional adapter, set `KNOWLEDGE_ENGINE=ragflow`, `RAGFLOW_BASE_URL`, and `RAGFLOW_API_KEY`. Integration with a real RAGFlow instance remains unverified. |
| Langfuse | Configure `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, and `LANGFUSE_SECRET_KEY` for tracing. |

Check connection status from the platform overview. The model catalog syncs to LiteLLM, and the gateway connection check uses `/v1/models` to verify gateway credentials and model permissions. To verify the local gateway flow, run `docker compose exec api python /app/scripts/check_gateway_e2e.py`. The script leaves a disabled `E2E Mock Chat` entry in the model catalog.

## Develop and stop

After pulling changes that include a migration, run `docker compose exec api alembic upgrade head`. After changing runtime or retrieval code, run `docker compose restart worker` to reload the worker.

```bash
docker compose exec api python -m unittest discover -s /app/tests
./scripts/test-postgres.sh
(cd backend && uvx ruff@0.14.0 check .)
docker compose exec web sh -c "npx tsc -b && npm run lint && npm run build"
```

The `scripts/check_*` integration checks require the services or credentials for the features they exercise. The versioned public API reference is at <http://localhost:8000/v1/docs> and tenant API keys authenticate public API calls.

Run `docker compose down` to stop the stack and retain its named volumes. For TLS, production credentials, and hosting configuration, see the [production deployment guide](./ops/deploy.md).

Copyright (c) 2026 LiZhi
