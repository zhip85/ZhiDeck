#!/usr/bin/env bash
set -euo pipefail
umask 077

files="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
repo="$(cd "$files/../../.." && pwd -P)"
. "$repo/scripts/test-stack-lib.sh"
mode="${1:-}"
toa_revision=23df1ac04c34fb028c89cbda7e3e073402db1348
readonly demo_project=zhideck-toa-metrics-demo
readonly owner_label=org.zhideck.toa-demo-run
readonly volume_keys=(frontend_node_modules knowledge_uploads postgres_data toa_data valkey_data prometheus_data grafana_data)
started_at=$SECONDS

usage() {
  echo "用法：$0 {seed|smoke} [ToA 仓库路径] | reset 演示目录 | down 演示目录" >&2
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

# Resolve Docker's context/host precedence, then pin all Docker calls to that socket.
docker_env=("PATH=$PATH" "HOME=$HOME")
if [[ -n "${DOCKER_CONFIG:-}" ]]; then docker_env+=("DOCKER_CONFIG=$DOCKER_CONFIG"); fi
endpoint="$(test_stack_docker_endpoint env -i "${docker_env[@]}" docker)"
if [[ "$endpoint" != unix:///* || ! -S "${endpoint#unix://}" ]]; then
  echo "演示仅支持本机 Docker Unix socket" >&2
  exit 2
fi

docker_local() {
  env -i "${docker_env[@]}" docker --host "$endpoint" "$@"
}

daemon="$(docker_local info --format '{{.ID}}')"
[[ "$daemon" =~ ^[[:alnum:]_.:-]+$ ]] || exit 1

image_layout=per-run
if [[ "$mode" == seed || "$mode" == smoke ]]; then
  temp_root="${TMPDIR:-/tmp}"
  web_port="${TOA_DEMO_WEB_PORT:-15173}"
  toa_repo="${2:-$repo/../ToA-Agent-Assistant}"
else
  output="$(cd "$2" && pwd -P)"
  if [[ ! -O "$output" || ! -O "$output/state" || ! -f "$output/state" ]] ||
     [[ -L "$output/state" ]]; then
    echo "请传入本命令生成的演示目录" >&2
    exit 2
  fi
  {
    IFS= read -r state_path
    IFS= read -r state_repo
    IFS= read -r state_daemon
    IFS= read -r run_id
    IFS= read -r web_port
    IFS= read -r admin_password
    IFS= read -r platform_password
  } < "$output/state" || usage
  # The original seven-line state uses the default Compose API/Worker tags.
  image_layout="$(sed -n '8p' "$output/state")"
  if [[ "$state_path" != "$output" || "$state_repo" != "$repo" || "$state_daemon" != "$daemon" ||
        ! "$run_id" =~ ^[0-9a-f]{32}$ ||
        ! "$admin_password" =~ ^Demo-[0-9a-f]{32}!$ || ! "$platform_password" =~ ^Demo-[0-9a-f]{32}!$ ||
        ( -n "$image_layout" && "$image_layout" != per-run ) ]]; then
    echo "演示目录与当前仓库或 Docker 实例不匹配，或状态文件已损坏" >&2
    exit 2
  fi
fi

if [[ ! "$web_port" =~ ^[1-9][0-9]{3,4}$ ]] || (( web_port > 65535 || web_port == 5173 )); then
  echo "演示端口须为 1000–65535 且避开 5173" >&2
  exit 2
fi

if [[ "$mode" != down ]]; then
  space_paths=("$repo" "$HOME")
  case "$mode" in
    smoke) space_paths+=("$temp_root") ;;
    reset) space_paths+=("$output") ;;
  esac
  require_test_stack_space "${space_paths[@]}"
  require_test_stack_docker_space "$endpoint" docker_local
fi

# Serialize demo commands on this daemon even though smoke has its own project.
lock="/tmp/$demo_project-$daemon.lock"
if ! mkdir "$lock"; then
  echo "已有演示命令在执行：$lock" >&2
  exit 2
fi

project_touched=false
created_output=
evidence=
app="http://127.0.0.1:$web_port"

compose() {
  env -i "${docker_env[@]}" \
    TOA_DEMO_FILES="$files" TOA_DEMO_SOURCE="$source" TOA_DEMO_WEB_PORT="$web_port" \
    TOA_DEMO_RUN_ID="$run_id" TOA_DEMO_VOLUME_PREFIX="$volume_prefix" TOA_DEMO_TARGET="$target" \
    TOA_DEMO_API_IMAGE="$api_image" TOA_DEMO_WORKER_IMAGE="$worker_image" \
    TOA_DEMO_BOOTSTRAP_KEY="$bootstrap_key" TOA_DEMO_SESSION_KEY="$session_key" \
    TOA_BASE_URL=http://toa:8080 APP_ORIGIN="$app" AUTH_SECRET="$auth_secret" \
    BOOTSTRAP_ADMIN_PASSWORD="$admin_password" BOOTSTRAP_PLATFORM_ADMIN_PASSWORD="$platform_password" \
    docker --host "$endpoint" compose --env-file /dev/null --project-directory "$repo" -p "$project" \
      -f "$repo/compose.yaml" -f "$files/compose.yaml" "$@"
}

reject_resources() {
  echo "演示项目的容器、网络或数据卷归属校验失败" >&2
  exit 2
}

check_resources() {
  local containers networks volumes resource key labels
  owned_volumes=()
  containers="$(docker_local ps -aq --filter "label=com.docker.compose.project=$project")"
  for resource in $containers; do
    labels="$(docker_local container inspect --format "{{index .Config.Labels \"$owner_label\"}}" "$resource")"
    [[ "$labels" == "$run_id" ]] || reject_resources
  done
  networks="$(docker_local network ls --format '{{.Name}}')"
  if [[ $'\n'"$networks"$'\n' == *$'\n'"${project}_default"$'\n'* ]]; then
    labels="$(docker_local network inspect --format "{{index .Labels \"$owner_label\"}}" "${project}_default")"
    [[ "$labels" == "$run_id" ]] || reject_resources
  fi
  volumes="$(docker_local volume ls --format '{{.Name}}')"
  for key in "${volume_keys[@]}"; do
    resource="${volume_prefix}_$key"
    if [[ $'\n'"$volumes"$'\n' == *$'\n'"$resource"$'\n'* ]]; then
      labels="$(docker_local volume inspect --format "{{index .Labels \"$owner_label\"}}:{{index .Labels \"com.docker.compose.project\"}}:{{index .Labels \"com.docker.compose.volume\"}}" "$resource")"
      [[ "$labels" == "$run_id:$project:$key" ]] || reject_resources
      owned_volumes+=("$resource")
    fi
  done
}

published_port() {
  local binding
  binding="$(compose port "$1" "$2")"
  if [[ "$binding" =~ ^127\.0\.0\.1:([1-9][0-9]{0,4})$ ]] && (( BASH_REMATCH[1] <= 65535 )); then
    printf '%s\n' "${BASH_REMATCH[1]}"
  else
    echo "演示服务 $1 未发布预期的本机回环端口" >&2
    return 2
  fi
}

verify_target() {
  local headers
  if ! headers="$(curl -q --noproxy '*' --fail --silent --show-error --max-time 5 \
    --dump-header - --output /dev/null --write-out '%{http_code}' "$1")" ||
     [[ "${headers##*$'\n'}" != 200 ]] ||
     ! printf '%s\n' "$headers" | tr -d '\r' | grep -Fxi "X-ZhiDeck-Demo-Target: $target" >/dev/null; then
    echo "演示地址归属校验失败：$1" >&2
    return 2
  fi
}

cleanup() {
  local status=$? resident image artifact
  trap - EXIT
  trap '' INT TERM
  if "$project_touched" && (( status != 0 )); then
    compose logs --no-color --tail 100 >&2 || true
  fi
  if "$project_touched"; then
    if [[ "$mode" == smoke || ( "$mode" == seed && "$status" != 0 ) ]]; then
      if compose down --volumes; then
        for image in "$api_image" "$worker_image" "$project-web:$run_id" "$project-toa:$run_id"; do
          if docker_local image inspect "$image" >/dev/null 2>&1; then
            docker_local image rm "$image" || status=1
          fi
        done
      else
        echo "隔离项目 $project 收尾失败（运行 ID $run_id）" >&2
        status=1
      fi
    elif (( status != 0 )); then
      compose down || status=1
    fi
  fi
  if [[ "$mode" == smoke && -n "${evidence:-}" ]]; then
    for artifact in metrics-disclosure.png metrics.json; do
      if [[ -f "$output/$artifact" ]]; then
        cp "$output/$artifact" "$evidence/" || status=1
      fi
    done
  fi
  if [[ -n "$created_output" ]] && { [[ "$mode" == smoke ]] || (( status != 0 )); }; then
    rm -rf -- "$created_output" || status=1
  fi
  resident="$(curl --noproxy '*' --max-time 10 -s -o /dev/null -w '%{http_code}' http://localhost:5173/ || true)"
  echo "常驻 5173 HTTP $resident"
  if [[ "$resident" != 200 ]]; then status=1; fi
  rmdir "$lock" || status=1
  exit "$status"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ "$mode" == seed || "$mode" == smoke ]]; then
  git -C "$toa_repo" cat-file -e "$toa_revision:to-a-service/uv.lock" || {
    echo "ToA 仓库须包含演示基线 $toa_revision" >&2
    exit 2
  }
  if [[ "$mode" == seed ]]; then
    temp_root="$repo/.local/toa-demo"
    mkdir -p "$temp_root"
    require_test_stack_space "$temp_root"
  elif [[ -n "${TOA_DEMO_EVIDENCE_DIR:-}" ]]; then
    require_test_stack_space "$TOA_DEMO_EVIDENCE_DIR"
    evidence="$(new_test_stack_dir "$TOA_DEMO_EVIDENCE_DIR" toa-evidence)"
    echo "冒烟证据目录 $evidence"
  fi
  created_output="$(new_test_stack_dir "$temp_root" toa-demo)"
  output="$(cd "$created_output" && pwd -P)"
  run_id="$(openssl rand -hex 16)"
  admin_password="Demo-$(openssl rand -hex 16)!"
  platform_password="Demo-$(openssl rand -hex 16)!"
  if [[ "$mode" == seed ]]; then
    printf '%s\n' "$output" "$repo" "$daemon" "$run_id" "$web_port" "$admin_password" "$platform_password" "$image_layout" > "$output/state"
    printf '%s\n' "$admin_password" > "$output/admin-password"
  fi
fi
source="$output/source"
project="$demo_project"
if [[ "$mode" == smoke ]]; then
  project="zhideck-toa-metrics-smoke-$run_id"
fi
api_image="$project-api"
worker_image="$project-worker"
if [[ "$image_layout" == per-run ]]; then
  api_image="$api_image:$run_id"
  worker_image="$worker_image:$run_id"
fi
volume_prefix="${project}_${run_id}"
echo "隔离项目 ${project}，演示目录 $output"
bootstrap_key="$(openssl rand -hex 32)"
session_key="$(openssl rand -hex 32)"
auth_secret="$(openssl rand -hex 32)"
target="$(openssl rand -hex 32)"

check_resources
if [[ "$mode" == down || "$mode" == reset ]]; then
  [[ ${#owned_volumes[@]} -gt 0 ]] || reject_resources
fi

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
    docker_local image inspect "$image" >/dev/null
  done <<< "$images"
  compose down --timeout 3
  docker_local volume rm "${owned_volumes[@]}"
  build_flags=(--no-build --pull never)
else
  mkdir "$source" "$output/tools"
  git -C "$toa_repo" archive "$toa_revision:to-a-service" | tar -xf - -C "$source"
  npm install --prefix "$output/tools" --no-audit --no-fund --no-save --ignore-scripts playwright@1.66.0
  if [[ "$mode" == smoke ]]; then
    export PLAYWRIGHT_BROWSERS_PATH="$output/browsers"
    "$output/tools/node_modules/.bin/playwright" install chromium
  fi
  build_flags=(--build)
fi

project_touched=true
compose up -d "${build_flags[@]}" --wait --wait-timeout 240
[[ "$(published_port web 5173)" == "$web_port" ]] || {
  echo "演示 Web 端口与预期不匹配" >&2
  exit 2
}
toa_port="$(published_port toa 8080)"
toa="http://127.0.0.1:$toa_port"
verify_target "$app/"
verify_target "$toa/readyz"
env -i "PATH=$PATH" "HOME=$HOME" "NO_PROXY=127.0.0.1" \
  "PLAYWRIGHT_BROWSERS_PATH=${PLAYWRIGHT_BROWSERS_PATH:-}" \
  TOA_DEMO_BOOTSTRAP_KEY="$bootstrap_key" TOA_DEMO_ADMIN_PASSWORD="$admin_password" \
  TOA_DEMO_PLATFORM_PASSWORD="$platform_password" \
  node "$files/smoke.cjs" "$mode" "$output" "$app" "$toa"
if [[ "$mode" != smoke ]]; then
  printf '演示已就绪（%s 秒）：%s/app-management/toa\n' "$(( SECONDS - started_at ))" "$app"
  printf '控制台登录 admin@beework.dev，密码文件 %s/admin-password\n' "$output"
  printf '重置：%q reset %q\n' "$files/demo.sh" "$output"
fi
