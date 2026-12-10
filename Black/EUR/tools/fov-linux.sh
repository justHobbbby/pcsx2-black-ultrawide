#!/usr/bin/env bash
set -euo pipefail

# Resolve the tools directory without losing spaces or colons in the path.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

exec python3 "$SCRIPT_DIR/linux/fovapp.py" "$@"
