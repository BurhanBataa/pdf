#!/usr/bin/env bash
set -euo pipefail

cd "$(cd "$(dirname "$0")" && pwd)"

if ! command -v pm2 >/dev/null 2>&1; then
    echo "ERROR: pm2 not found. Run ./setup-ubuntu.sh first."
    exit 1
fi

chmod +x run-web.sh

export PLAYWRIGHT_BROWSERS_PATH="$(pwd)/.playwright"

if [ -x ".venv/bin/playwright" ]; then
    .venv/bin/playwright install chromium
fi

if pm2 describe pdf-replace >/dev/null 2>&1; then
    pm2 restart pdf-replace --update-env
else
    pm2 start ecosystem.config.cjs
fi

pm2 save
pm2 status pdf-replace
