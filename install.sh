#!/bin/bash
# Sets Karu up in this folder: Python packages, config.json, Karu's key. Changes nothing outside the folder.
#   ./install.sh             the folder
#   ./install.sh services    also writes the three systemd services (asks for sudo)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
ROOT=$PWD
PY=${PYTHON:-python3}
"$PY" -c 'import sys; sys.exit("Karu needs Python 3.11 or newer") if sys.version_info < (3, 11) else None'

[ -x venv/bin/python ] || "$PY" -m venv venv
venv/bin/pip install -q --upgrade pip
venv/bin/pip install -q -r requirements.txt

if [ ! -f config.json ]; then cp config.example.json config.json; echo "Made config.json: put your names, time zone and place in it."; fi
mkdir -p data && chmod 700 data
if [ ! -s data/token ]; then (umask 077; venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))' > data/token); echo "Made Karu's key: data/token (it opens everything, keep it to yourself)."; fi
(cd taskd && ../venv/bin/python -c 'import config; print("config.json is fine:", config.OWNER, "+", config.PARTNER, "·", config.TZ_NAME)')

if [ "${1:-}" = services ]; then
  for s in taskd-api taskd-worker taskd-automations; do
    sed "s|@USER@|$(id -un)|g; s|@ROOT@|$ROOT|g" "deploy/$s.service" | sudo tee "/etc/systemd/system/$s.service" >/dev/null
  done
  sudo systemctl daemon-reload
  sudo systemctl enable --now taskd-api taskd-worker taskd-automations
  echo "Running. Open http://127.0.0.1:8700/dash on this machine."
else
  echo "To try it:  cd taskd && ../venv/bin/uvicorn api:app --host 127.0.0.1 --port 8700 --no-proxy-headers"
fi
