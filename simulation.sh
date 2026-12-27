#!/usr/bin/env bash
# Tries EasyRIG with a simulated FTDX10, no radio needed. Works on Mac and Linux.
set -euo pipefail

# As a function, so that an update may replace this file while it is running.
main() {
  local code=0
  cd "$(dirname "$0")"
  command -v python3 >/dev/null || { echo "Python 3 is missing: https://www.python.org/downloads/"; exit 1; }
  if ! .venv/bin/python -c "import aiohttp" 2>/dev/null; then
    python3 -m venv .venv
    .venv/bin/python -m pip install -q aiohttp
  fi
  # Python from python.org brings no certificates on a Mac, so HTTPS to GitHub, QRZ.com and HamQTH would fail.
  if [ "$(uname -s)" = Darwin ] && [ -z "${SSL_CERT_FILE:-}" ]; then
    .venv/bin/python -c "import certifi" 2>/dev/null || .venv/bin/python -m pip install -q certifi
    SSL_CERT_FILE=$(.venv/bin/python -m certifi)
    export SSL_CERT_FILE
  fi
  # A folder from git can be updated from the page, in the settings under SYSTEM.
  if [ -e .git ] && command -v git >/dev/null; then export EASYRIG_GIT=$PWD; fi
  .venv/bin/python -m easyrig --sim --data "$HOME/.easyrig-simulation" --https-port 8443 --http-port 8080 "$@" || code=$?
  [ $code = 42 ] || exit $code
  echo "Starting the new version."
  exec bash ./simulation.sh "$@"
}

main "$@"
exit
