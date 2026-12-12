#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
. ./scripts/test-stack-lib.sh

temp_root="${TMPDIR:-/tmp}"
docker_root=$(docker info --format '{{.DockerRootDir}}')
if [ -d "$docker_root" ]; then
  require_test_stack_space "$docker_root"
fi
require_test_stack_space "$PWD" "$HOME" "$temp_root"

if [ ! -r .env.prod ]; then
  echo "missing .env.prod for the local production smoke test" >&2
  exit 1
fi
if grep -Eq '^[A-Z0-9_]+=.*CHANGE_ME' .env.prod; then
  echo "production environment still contains CHANGE_ME placeholders" >&2
  exit 1
fi

work_dir=
stack_started=false
cleanup() {
  status=$?
  trap - EXIT
  trap '' INT TERM
  if "$stack_started"; then
    if compose down --volumes --rmi local; then
      if docker image inspect "$project-web" >/dev/null 2>&1; then
        docker image rm "$project-web" || status=1
      fi
    else
      printf 'Could not remove smoke project %s.\n' "$project" >&2
      status=1
    fi
  fi
  if [ -n "$work_dir" ]; then
    rm -rf -- "$work_dir" || status=1
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

work_dir=$(new_test_stack_dir "$temp_root" prod-smoke)
# Reserve a distinct Compose project and Web image tag for each smoke run.
project="zhideck-$(basename "$work_dir" | tr '[:upper:].' '[:lower:]-')"
printf 'services:\n  web:\n    image: %s-web\n' "$project" > "$work_dir/compose.yaml"

compose() {
  docker compose --project-directory "$PWD" -p "$project" --env-file .env.prod \
    -f compose.prod.yaml -f "$work_dir/compose.yaml" "$@"
}

caddyfile=$(sed -n 's/^CADDYFILE_PATH=//p' .env.prod | tail -n 1)
caddyfile=${caddyfile:-./config/caddy/Caddyfile.local}
curl_https() {
  case "$domain:$caddyfile" in
    localhost:*|127.0.0.1:*|*Caddyfile.local) curl --insecure "$@" ;;
    *) curl "$@" ;;
  esac
}

# Use the same environment resolution and new-name precedence as Compose.
compose_env=$(compose config --environment)
domain=$(printf '%s\n' "$compose_env" | awk '
  /^ZHIDECK_DOMAIN=/ { current = substr($0, length("ZHIDECK_DOMAIN=") + 1) }
  /^BEEWORK_DOMAIN=/ { legacy = substr($0, length("BEEWORK_DOMAIN=") + 1) }
  END { print (current != "" ? current : legacy) }
')
unset compose_env
compose config --quiet
stack_started=true
compose up -d --build

attempt=0
until curl_https --fail --silent --show-error "https://${domain}/health/ready" >/dev/null; do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 30 ]; then
    compose ps
    compose logs --tail=100 api web proxy
    exit 1
  fi
  sleep 2
done

curl_https --fail --silent --show-error "https://${domain}/" >/dev/null
compose exec -T api python -c "from zhideck.config import settings; assert settings.environment == 'production' and settings.auth_cookie_secure"
compose exec -T api python -c "from sqlalchemy import select; from zhideck.config import settings; from zhideck.db import SessionLocal; from zhideck.models import User; db = SessionLocal(); user = db.scalar(select(User).where(User.email == settings.bootstrap_platform_admin_email.strip().lower())); assert user is not None and user.is_platform_admin; db.close()"

multi_tenant=$(sed -n 's/^MULTI_TENANT_ENABLED=//p' .env.prod | tail -n 1)
multi_tenant=${multi_tenant:-true}
if [ "$multi_tenant" = "false" ]; then
  # Single-company install: the fixed tenant exists, its administrator is a member, and the platform tenant module is off.
  compose exec -T api python -c "from sqlalchemy import select; from zhideck.config import settings; from zhideck.db import SessionLocal; from zhideck.models import Membership, Tenant, User; db = SessionLocal(); tenant = db.scalar(select(Tenant).where(Tenant.slug == settings.single_tenant_slug.strip())); user = db.scalar(select(User).where(User.email == settings.bootstrap_admin_email.strip().lower())); membership = db.scalar(select(Membership).where(Membership.tenant_id == tenant.id, Membership.user_id == user.id)) if tenant and user else None; assert tenant is not None and user is not None and membership is not None and membership.role == 'tenant_admin'; db.close()"
  compose exec -T api python - <<'PY'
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

compose ps
echo "production compose smoke test passed"
