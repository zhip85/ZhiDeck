#!/usr/bin/env bash
set -euo pipefail
umask 077

files="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
repo="$(cd "$files/../../.." && pwd -P)"
mode="${1:-}"
toa_revision=23df1ac04c34fb028c89cbda7e3e073402db1348
started_at=$SECONDS

usage() {
  echo "用法：$0 seed [ToA 仓库路径] | reset 演示目录 | down 演示目录" >&2
  exit 2
}

case "$mode" in
  seed|smoke) [[ "$#" -le 2 ]] || usage ;;
  reset|down) [[ "$#" -eq 2 ]] || usage ;;
  *) usage ;;
esac

for command in docker curl openssl; do
  command -v "$command" >/dev/null || { echo "缺少命令 $command" >&2; exit 1; }
done

# Use the selected Docker connection, but ignore application environment overrides.
docker_env=("PATH=$PATH" "HOME=$HOME")
for name in DOCKER_CONFIG DOCKER_CONTEXT DOCKER_HOST DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH SSH_AUTH_SOCK; do
  if [[ -n "${!name:-}" ]]; then docker_env+=("$name=${!name}"); fi
done
daemon="$(env -i "${docker_env[@]}" docker info --format '{{.ID}}')"
[[ -n "$daemon" ]] || exit 1

if [[ "$mode" == seed || "$mode" == smoke ]]; then
  web_port="${TOA_DEMO_WEB_PORT:-15173}"
  toa_repo="${2:-$repo/../ToA-Agent-Assistant}"
else
  output="$(cd "$2" && pwd -P)"
  project="${output##*/}"
  if [[ ! "$project" =~ ^toa-demo-data-[0-9a-f]{20}$ || ! -O "$output" || ! -f "$output/state" ]] ||
     [[ -L "$output/state" ]]; then
    echo "请传入本命令生成的演示目录" >&2
    exit 2
  fi
  {
    IFS= read -r state_repo
    IFS= read -r state_daemon
    IFS= read -r web_port
    IFS= read -r admin_password
    IFS= read -r platform_password
  } < "$output/state"
  if [[ "$state_repo" != "$repo" || "$state_daemon" != "$daemon" ||
        ! "$admin_password" =~ ^Demo-[0-9a-f]{32}!$ || ! "$platform_password" =~ ^Demo-[0-9a-f]{32}!$ ]]; then
    echo "演示目录与当前仓库或 Docker 实例不匹配，或状态文件已损坏" >&2
    exit 2
  fi
fi

if [[ ! "$web_port" =~ ^[1-9][0-9]{3,4}$ ]] || (( web_port > 65535 || web_port == 5173 )); then
  echo "演示端口须为 1000–65535 且避开 5173" >&2
  exit 2
fi

if [[ "$mode" == seed || "$mode" == smoke ]]; then
  git -C "$toa_repo" cat-file -e "$toa_revision:to-a-service/uv.lock" || {
    echo "ToA 仓库须包含演示基线 $toa_revision" >&2
    exit 2
  }
  temp_root="${TMPDIR:-/tmp}"
  project="toa-demo-data-$(openssl rand -hex 10)"
  output="${temp_root%/}/$project"
  mkdir "$output"
  output="$(cd "$output" && pwd -P)"
  admin_password="Demo-$(openssl rand -hex 16)!"
  platform_password="Demo-$(openssl rand -hex 16)!"
  printf '%s\n' "$repo" "$daemon" "$web_port" "$admin_password" "$platform_password" > "$output/state"
  printf '%s\n' "$admin_password" > "$output/admin-password"
fi

if ! mkdir "$output/lock"; then
  echo "演示目录已有命令在执行：$output" >&2
  exit 2
fi

project_touched=false
source="$output/source"
app="http://127.0.0.1:$web_port"

compose() {
  env -i "${docker_env[@]}" \
    TOA_DEMO_FILES="$files" TOA_DEMO_SOURCE="$source" TOA_DEMO_WEB_PORT="$web_port" \
    TOA_DEMO_BOOTSTRAP_KEY="$bootstrap_key" TOA_DEMO_SESSION_KEY="$session_key" \
    TOA_BASE_URL=http://toa:8080 APP_ORIGIN="$app" AUTH_SECRET="$auth_secret" \
    BOOTSTRAP_ADMIN_PASSWORD="$admin_password" BOOTSTRAP_PLATFORM_ADMIN_PASSWORD="$platform_password" \
    docker compose --env-file /dev/null --project-directory "$repo" -p "$project" \
      -f "$repo/compose.yaml" -f "$files/compose.yaml" "$@"
}

cleanup() {
  status=$?
  trap - EXIT
  if "$project_touched" && (( status != 0 )); then
    compose logs --no-color --tail 100 > "$output/compose.log" 2>&1 || true
    echo "演示准备失败，日志 $output/compose.log" >&2
  fi
  if "$project_touched" && { [[ "$mode" == smoke ]] || (( status != 0 )); }; then
    compose down || status=1
  fi
  resident="$(curl --noproxy '*' --max-time 10 -s -o /dev/null -w '%{http_code}' http://localhost:5173/ || true)"
  echo "常驻 5173 HTTP $resident"
  if [[ "$resident" != 200 ]]; then status=1; fi
  rmdir "$output/lock"
  exit "$status"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
echo "隔离项目 ${project}，演示目录 $output"
bootstrap_key="$(openssl rand -hex 32)"
session_key="$(openssl rand -hex 32)"
auth_secret="$(openssl rand -hex 32)"

if [[ "$mode" == down ]]; then
  compose down
  echo "隔离项目已关闭，数据卷保留"
  exit
fi

command -v node >/dev/null || { echo "缺少命令 node" >&2; exit 1; }
if [[ "$mode" == reset ]]; then
  [[ -f "$output/tools/node_modules/playwright/package.json" &&
     -f "$source/tests/fixtures/FX-METRIC-1.json" ]] || {
    echo "演示准备未完成，请重新执行 seed" >&2
    exit 2
  }
  # Resolve cached images before deleting this project's volumes.
  images="$(compose config --images)"
  while IFS= read -r image; do
    env -i "${docker_env[@]}" docker image inspect "$image" >/dev/null
  done <<< "$images"
  compose down --volumes --timeout 3
  build_flags=(--no-build --pull never)
else
  mkdir "$source" "$output/tools"
  git -C "$toa_repo" archive "$toa_revision:to-a-service" | tar -xf - -C "$source"
  npm install --prefix "$output/tools" --no-audit --no-fund --no-save --ignore-scripts playwright@1.66.0
  if [[ "$mode" == smoke ]]; then
    "$output/tools/node_modules/.bin/playwright" install chromium
  fi
  build_flags=(--build)
fi

project_touched=true
compose up -d "${build_flags[@]}" --wait --wait-timeout 240
toa="http://$(compose port toa 8080)"
TOA_DEMO_BOOTSTRAP_KEY="$bootstrap_key" TOA_DEMO_ADMIN_PASSWORD="$admin_password" \
  TOA_DEMO_PLATFORM_PASSWORD="$platform_password" \
  node "$files/smoke.cjs" "$mode" "$output" "$app" "$toa"
if [[ "$mode" != smoke ]]; then
  printf '演示已就绪（%s 秒）：%s/app-management/toa\n' "$(( SECONDS - started_at ))" "$app"
  printf '控制台登录 admin@beework.dev，密码文件 %s/admin-password\n' "$output"
  printf '重置：%q reset %q\n' "$files/demo.sh" "$output"
fi
