#!/usr/bin/env bash
set -euo pipefail

# CLI pnach + optional live apply (no GUI), for tests and terminal users.
# Pass a vertical FOV after the script name, or omit it to use config.ini.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TOOLS_DIR="$(dirname -- "$SCRIPT_DIR")"

if command -v python3 >/dev/null 2>&1; then
    PY=python3
elif command -v python >/dev/null 2>&1; then
    PY=python
else
    echo "Error: Python 3 is required but was not found." >&2
    exit 1
fi

exec "$PY" "$TOOLS_DIR/common/appcore.py" --config "$TOOLS_DIR/config.ini" --apply "$@"
