#!/bin/sh
set -eu

compose="docker compose --env-file .env.prod -f compose.prod.yaml"
domain=$(sed -n 's/^BEEWORK_DOMAIN=//p' .env.prod | tail -n 1)
domain=${domain:-localhost}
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
$compose exec -T api python -c "from beework.config import settings; assert settings.environment == 'production' and settings.auth_cookie_secure"
$compose exec -T api python -c "from sqlalchemy import select; from beework.config import settings; from beework.db import SessionLocal; from beework.models import User; db = SessionLocal(); user = db.scalar(select(User).where(User.email == settings.bootstrap_platform_admin_email.strip().lower())); assert user is not None and user.is_platform_admin; db.close()"
$compose ps
echo "production compose smoke test passed"
