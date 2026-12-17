#!/bin/zsh
# Double-click in Finder to open the indications cockpit in your browser.
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
exec .venv/bin/python -m cockpit.server
