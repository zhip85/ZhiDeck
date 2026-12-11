#!/bin/sh
set -eu

compose="docker compose --env-file .env.prod -f compose.prod.yaml"
if grep -Eq '^[A-Z0-9_]+=.*CHANGE_ME' .env.prod; then
  echo "production environment still contains CHANGE_ME placeholders" >&2
  exit 1
fi

caddyfile=$(sed -n 's/^CADDYFILE_PATH=//p' .env.prod | tail -n 1)
caddyfile=${caddyfile:-./config/caddy/Caddyfile.local}
curl_https() {
  case "$domain:$caddyfile" in
    localhost:*|127.0.0.1:*|*Caddyfile.local) curl --insecure "$@" ;;
    *) curl "$@" ;;
  esac
}

# Use the same environment resolution and new-name precedence as Compose.
compose_env=$($compose config --environment)
domain=$(printf '%s\n' "$compose_env" | awk '
  /^ZHIDECK_DOMAIN=/ { current = substr($0, length("ZHIDECK_DOMAIN=") + 1) }
  /^BEEWORK_DOMAIN=/ { legacy = substr($0, length("BEEWORK_DOMAIN=") + 1) }
  END { print (current != "" ? current : legacy) }
')
unset compose_env
$compose config --quiet
$compose up -d --build

attempt=0
until curl_https --fail --silent --show-error "https://${domain}/health/ready" >/dev/null; do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 30 ]; then
    $compose ps
    $compose logs --tail=100 api web proxy
    exit 1
  fi
  sleep 2
done

curl_https --fail --silent --show-error "https://${domain}/" >/dev/null
$compose exec -T api python -c "from zhideck.config import settings; assert settings.environment == 'production' and settings.auth_cookie_secure"
$compose exec -T api python -c "from sqlalchemy import select; from zhideck.config import settings; from zhideck.db import SessionLocal; from zhideck.models import User; db = SessionLocal(); user = db.scalar(select(User).where(User.email == settings.bootstrap_platform_admin_email.strip().lower())); assert user is not None and user.is_platform_admin; db.close()"

multi_tenant=$(sed -n 's/^MULTI_TENANT_ENABLED=//p' .env.prod | tail -n 1)
multi_tenant=${multi_tenant:-true}
if [ "$multi_tenant" = "false" ]; then
  # Single-company install: the fixed tenant exists, its administrator is a member, and the platform tenant module is off.
  $compose exec -T api python -c "from sqlalchemy import select; from zhideck.config import settings; from zhideck.db import SessionLocal; from zhideck.models import Membership, Tenant, User; db = SessionLocal(); tenant = db.scalar(select(Tenant).where(Tenant.slug == settings.single_tenant_slug.strip())); user = db.scalar(select(User).where(User.email == settings.bootstrap_admin_email.strip().lower())); membership = db.scalar(select(Membership).where(Membership.tenant_id == tenant.id, Membership.user_id == user.id)) if tenant and user else None; assert tenant is not None and user is not None and membership is not None and membership.role == 'tenant_admin'; db.close()"
  $compose exec -T api python - <<'PY'
from zhideck.deployment import require_multi_tenant
from zhideck.errors import ApiError

try:
    require_multi_tenant()
except ApiError as error:
    assert error.status_code == 404, error.status_code
else:
    raise SystemExit("expected require_multi_tenant to fail when MULTI_TENANT_ENABLED=false")
PY
fi

$compose ps
echo "production compose smoke test passed"
