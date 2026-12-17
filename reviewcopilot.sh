#!/usr/bin/env bash
# Command-line entry point (for scripts and AI agents). Example:
#   ./reviewcopilot.sh models --provider openai
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ ! -d "$DIR/.venv" ]; then
  python3 -m venv "$DIR/.venv" >&2
  "$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt" >&2
fi
# Run from the caller's directory so relative paths (--input, --criteria, --pdf-dir) work.
PYTHONPATH="$DIR${PYTHONPATH:+:$PYTHONPATH}" exec "$DIR/.venv/bin/python" -m reviewcopilot "$@"
