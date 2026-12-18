#!/usr/bin/env bash
# One-command launcher for ReviewCopilot (macOS / Linux).
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "Creating virtual environment (first run only)..."
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
fi
# (Re)install dependencies whenever requirements.txt changes
if ! cmp -s requirements.txt .venv/.requirements.installed 2>/dev/null; then
  echo "Installing dependencies..."
  .venv/bin/pip install -q -r requirements.txt && cp requirements.txt .venv/.requirements.installed
fi
exec .venv/bin/python app.py "$@"
