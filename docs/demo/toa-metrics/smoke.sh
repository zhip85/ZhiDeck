#!/usr/bin/env bash
set -euo pipefail

files="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$files/demo.sh" smoke "$@"
