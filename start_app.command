#!/bin/bash
# Double-click on a Mac, or run ./start_app.command in the VS Code terminal.
cd "$(dirname "$0")" || exit 1
for p in python3.13 python3.12 python3.11 python3.10 python3; do
  command -v $p >/dev/null && $p -c 'import sys; sys.exit(sys.version_info < (3,10))' 2>/dev/null && PY=$p && break
done
if [ -z "$PY" ]; then
  echo "You need Python 3.10 or newer. Install it from https://www.python.org/downloads/ and start this again."
  read -r; exit 1
fi
if [ ! -x .venv/bin/streamlit ]; then
  echo "First start: installing what the app needs (about a minute)..."
  $PY -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -r requirements.txt || { echo "Installation failed."; read -r; exit 1; }
fi
# Rebuild if the server delivered new days since the last build
newest=$(ls data/live/raw/manifest_*.json 2>/dev/null | tail -1)
if [ -n "$newest" ] && [ "$newest" -nt data/published/live/meta.json ]; then .venv/bin/python -m pipeline.build live; fi
.venv/bin/streamlit run app.py
