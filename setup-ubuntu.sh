#!/usr/bin/env bash
set -euo pipefail

cd "$(cd "$(dirname "$0")" && pwd)"

if [ "$(id -u)" -eq 0 ]; then
    SUDO=""
else
    SUDO="sudo"
fi

echo "Installing Ubuntu packages..."
$SUDO apt-get update
$SUDO apt-get install -y python3 python3-venv python3-pip libatomic1 nodejs npm
$SUDO npm install -g pm2

echo "Creating virtual environment..."
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

echo "Installing Playwright Chromium and Linux libraries..."
export PLAYWRIGHT_BROWSERS_PATH="$(pwd)/.playwright"
$SUDO .venv/bin/playwright install-deps chromium
.venv/bin/playwright install chromium
chmod -R a+rX .playwright

chmod +x ireedui.sh ireedui.py setup-ubuntu.sh run-web.sh start-pm2.sh app.py

mkdir -p input output

echo
echo "Setup finished."
echo "Start website with PM2: ./start-pm2.sh"
echo "Then open: http://pdf.minihouse.mn"
echo "CLI still works: ./ireedui.sh"
