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

new_test_stack_dir() {
  mktemp -d "${1%/}/$(date +%F)-$2.XXXXXXXX"
}
