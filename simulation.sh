#!/usr/bin/env bash
# Tries EasyRIG with a simulated FTDX10, no radio needed. Works on Mac and Linux.
set -euo pipefail
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3 is missing: https://www.python.org/downloads/"; exit 1; }
if ! .venv/bin/python -c "import aiohttp" 2>/dev/null; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -q aiohttp
fi
exec .venv/bin/python -m easyrig --sim --data "$HOME/.easyrig-simulation" --https-port 8443 --http-port 8080 "$@"
