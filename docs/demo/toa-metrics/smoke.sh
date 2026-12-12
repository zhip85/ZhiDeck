#!/usr/bin/env bash
set -euo pipefail

files="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$files/../../.." && pwd)"
toa_repo="${1:-$repo/../ToA-Agent-Assistant}"
web_port="${TOA_DEMO_WEB_PORT:-15173}"
toa_revision=23df1ac04c34fb028c89cbda7e3e073402db1348

for command in docker git node npm curl openssl; do
  command -v "$command" >/dev/null || { echo "缺少命令 $command" >&2; exit 1; }
done
if [[ "$#" -gt 1 || ! "$web_port" =~ ^[1-9][0-9]{3,4}$ ]] || (( web_port > 65535 || web_port == 5173 )); then
  echo "用法：$0 [ToA 仓库路径]，TOA_DEMO_WEB_PORT 须为 1000–65535 且避开 5173" >&2
  exit 2
fi
if ! git -C "$toa_repo" cat-file -e "$toa_revision:to-a-service/uv.lock"; then
  echo "ToA 仓库须包含演示基线 $toa_revision" >&2
  exit 2
fi

temp_root="${TMPDIR:-/tmp}"
output="$(mktemp -d "${temp_root%/}/toa-metrics.XXXXXXXX")"
project="toa-demo-$(openssl rand -hex 5)"
source="$output/source"
bootstrap_key="$(openssl rand -hex 32)"
session_key="$(openssl rand -hex 32)"
admin_password="Demo-$(openssl rand -hex 16)!"
platform_password="Demo-$(openssl rand -hex 16)!"
app="http://127.0.0.1:$web_port"
mkdir -p "$source" "$output/tools"
echo "隔离项目 ${project}，证据目录 $output"

# Ignore application settings from the caller and the resident checkout's .env.
docker_env=("PATH=$PATH" "HOME=$HOME")
for name in DOCKER_CONFIG DOCKER_CONTEXT DOCKER_HOST DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH SSH_AUTH_SOCK; do
  if [[ -n "${!name:-}" ]]; then docker_env+=("$name=${!name}"); fi
done
compose() {
  env -i "${docker_env[@]}" \
    TOA_DEMO_FILES="$files" TOA_DEMO_SOURCE="$source" TOA_DEMO_WEB_PORT="$web_port" \
    TOA_DEMO_BOOTSTRAP_KEY="$bootstrap_key" TOA_DEMO_SESSION_KEY="$session_key" \
    TOA_BASE_URL=http://toa:8080 APP_ORIGIN="$app" \
    BOOTSTRAP_ADMIN_PASSWORD="$admin_password" BOOTSTRAP_PLATFORM_ADMIN_PASSWORD="$platform_password" \
    docker compose --env-file /dev/null --project-directory "$repo" -p "$project" \
      -f "$repo/compose.yaml" -f "$files/compose.yaml" "$@"
}

cleanup() {
  status=$?
  trap - EXIT
  if (( status != 0 )); then
    compose logs --no-color --tail 100 > "$output/compose.log" 2>&1 || true
    echo "冒烟未通过，容器日志 $output/compose.log" >&2
  fi
  if compose down; then
    echo "隔离项目 $project 已 down，保留卷"
  else
    status=1
  fi
  resident="$(curl --noproxy '*' --max-time 10 -s -o /dev/null -w '%{http_code}' http://localhost:5173/ || true)"
  echo "常驻 5173 HTTP $resident"
  if [[ "$resident" != 200 ]]; then status=1; fi
  exit "$status"
}

git -C "$toa_repo" archive "$toa_revision:to-a-service" | tar -xf - -C "$source"
npm install --prefix "$output/tools" --no-audit --no-fund --no-save --ignore-scripts playwright@1.66.0
"$output/tools/node_modules/.bin/playwright" install chromium

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
compose up -d --build --wait --wait-timeout 240
toa="http://$(compose port toa 8080)"
TOA_DEMO_BOOTSTRAP_KEY="$bootstrap_key" TOA_DEMO_ADMIN_PASSWORD="$admin_password" \
  TOA_DEMO_PLATFORM_PASSWORD="$platform_password" \
  node "$files/smoke.cjs" "$output" "$app" "$toa"
