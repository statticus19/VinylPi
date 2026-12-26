#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [[ $EUID -ne 0 ]]; then
  exec sudo -E bash "$0" "$@"
fi
export VINYLPI_SOURCE_ROOT="$ROOT_DIR"
exec python3 "$ROOT_DIR/tools/installer.py" "$@"
