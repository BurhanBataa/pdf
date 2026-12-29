#!/usr/bin/env bash
set -euo pipefail

cd "$(cd "$(dirname "$0")" && pwd)"

export PYTHONIOENCODING=utf-8
export LANG="${LANG:-C.UTF-8}"
export LC_ALL="${LC_ALL:-C.UTF-8}"
export PLAYWRIGHT_BROWSERS_PATH="$(pwd)/.playwright"

if [ -f .env ]; then
    set -a
    . ./.env
    set +a
fi

if [ -x ".venv/bin/python" ]; then
    PYTHON=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON="python3"
else
    echo "ERROR: python3 not found. Run ./setup-ubuntu.sh first."
    exit 1
fi

echo "Open http://pdf.minihouse.mn"
exec "$PYTHON" app.py
