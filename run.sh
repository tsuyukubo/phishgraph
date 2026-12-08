#!/bin/sh
# PhishGraph quick start: venv -> deps -> seed the Relate store -> serve the UI.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python seed.py
echo "Open http://127.0.0.1:8000"
.venv/bin/python app.py
