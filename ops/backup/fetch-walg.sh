#!/bin/sh
# Download the pinned WAL-G release for the build machine's CPU and check its SHA-256 (T-122). Run before `docker build`; set
# https_proxy / all_proxy first if GitHub is not reachable directly. Writes ./wal-g (ignored by git).
set -eu
VERSION="${WALG_VERSION:-v3.0.9}"
case "${1:-$(uname -m)}" in
  x86_64|amd64) arch=amd64; sum=d6795c663894d836ba20840bffe8970aed81bbe25d3151bd4951f6f9c362def9 ;;
  arm64|aarch64) arch=aarch64; sum=072eb4a4a119f817e1fa888c64a776b01e3453b2e0d967a67d149adb18fde652 ;;
  *) echo "unsupported architecture" >&2; exit 1 ;;
esac
cd "$(dirname "$0")"
curl -fL --retry 3 -o wal-g "https://github.com/wal-g/wal-g/releases/download/${VERSION}/wal-g-pg-22.04-${arch}"
if command -v sha256sum >/dev/null 2>&1; then echo "${sum}  wal-g" | sha256sum -c -; else echo "${sum}  wal-g" | shasum -a 256 -c -; fi
chmod 0755 wal-g
