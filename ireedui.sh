#!/usr/bin/env bash
set -euo pipefail

cd "$(cd "$(dirname "$0")" && pwd)"

export PYTHONIOENCODING=utf-8
export LANG="${LANG:-C.UTF-8}"
export LC_ALL="${LC_ALL:-C.UTF-8}"

if [ -x ".venv/bin/python" ]; then
    PYTHON=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON="python3"
else
    echo "ERROR: python3 not found. Run ./setup-ubuntu.sh first."
    exit 1
fi

if [ "$#" -eq 0 ]; then
    set -- --interactive
fi

START="$(date +%s)"
set +e
"$PYTHON" ireedui.py "$@"
RESULT=$?
set -e
ELAPSED="$(( $(date +%s) - START ))"

if command -v notify-send >/dev/null 2>&1; then
    if [ "$RESULT" -eq 0 ]; then
        notify-send "PDF Text Replace" "Process finished in ${ELAPSED} seconds."
    else
        notify-send "PDF Text Replace" "Process failed."
    fi
fi

exit "$RESULT"
