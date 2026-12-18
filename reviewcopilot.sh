#!/usr/bin/env bash
# Command-line entry point (for scripts and AI agents). Example:
#   ./reviewcopilot.sh models --provider openai
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ ! -d "$DIR/.venv" ]; then
  python3 -m venv "$DIR/.venv" >&2
fi
if ! cmp -s "$DIR/requirements.txt" "$DIR/.venv/.requirements.installed" 2>/dev/null; then
  "$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt" >&2 && cp "$DIR/requirements.txt" "$DIR/.venv/.requirements.installed"
fi
# Run from the caller's directory so relative paths (--input, --criteria, --pdf-dir) work.
PYTHONPATH="$DIR${PYTHONPATH:+:$PYTHONPATH}" exec "$DIR/.venv/bin/python" -m reviewcopilot "$@"
