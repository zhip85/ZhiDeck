#!/bin/sh
# Source from scripts that start a disposable Compose stack.

require_test_stack_space() {
  local path usage available minimum
  minimum=$((15 * 1024 * 1024))
  for path in "$@"; do
    if ! usage=$(LC_ALL=C df -kP "$path") ||
       ! available=$(printf '%s\n' "$usage" | LC_ALL=C awk '
         NR == 2 && NF >= 6 && $4 ~ /^[0-9]+$/ { available = $4 }
         END { if (NR != 2 || available == "") exit 1; print available }
       '); then
      printf '无法通过 df 确认 %s 的可用空间，拒绝启动隔离栈。\n' "$path" >&2
      return 1
    fi
    if [ "$available" -lt "$minimum" ]; then
      printf '磁盘空间不足：%s 可用 %s KiB，最低需要 15 GiB（%s KiB），拒绝启动隔离栈。\n' \
        "$path" "$available" "$minimum" >&2
      return 1
    fi
  done
}

test_stack_docker_endpoint() {
  local context=${DOCKER_CONTEXT:-}
  if [ -n "${DOCKER_HOST:-}" ] && { [ -z "$context" ] || [ "$context" = default ]; }; then
    printf '%s\n' "$DOCKER_HOST"
    return
  fi
  if [ -z "$context" ]; then
    context=$("$@" context show) || return 1
  fi
  "$@" context inspect --format '{{.Endpoints.docker.Host}}' "$context"
}

require_test_stack_docker_space() {
  local endpoint=$1 daemon_os daemon_name docker_root
  shift
  case "$endpoint" in
    unix:///*) ;;
    *) printf '无法确认 Docker 数据目录的可用空间：需要本机 Unix socket，拒绝启动隔离栈。\n' >&2
       return 1 ;;
  esac
  # A VM/remote daemon can report a path that also exists on the client.
  if [ ! -S "${endpoint#unix://}" ] || [ "$(uname -s)" != Linux ] ||
     ! daemon_os=$("$@" info --format '{{.OperatingSystem}}') ||
     ! daemon_name=$("$@" info --format '{{.Name}}') ||
     [ -z "$daemon_os" ] || [ "$daemon_os" = 'Docker Desktop' ] ||
     [ -z "$daemon_name" ] || [ "$daemon_name" != "$(hostname)" ] ||
     ! docker_root=$("$@" info --format '{{.DockerRootDir}}') ||
     [ "${docker_root#/}" = "$docker_root" ] || [ ! -d "$docker_root" ]; then
    printf '无法通过 df 确认 Docker 数据目录的可用空间，需要可访问数据目录的本机 Linux Docker 引擎，拒绝启动隔离栈。\n' >&2
    return 1
  fi
  require_test_stack_space "$docker_root"
}

new_test_stack_dir() {
  mktemp -d "${1%/}/$(date +%F)-$2.XXXXXXXX"
}
