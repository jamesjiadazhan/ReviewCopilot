@echo off
REM Command-line entry point (for scripts and AI agents). Example: reviewcopilot.bat models
set DIR=%~dp0
if not exist "%DIR%.venv" (
  python -m venv "%DIR%.venv" 1>&2
  "%DIR%.venv\Scripts\pip" install -q -r "%DIR%requirements.txt" 1>&2
)
REM Run from the caller's directory so relative paths work.
set PYTHONPATH=%DIR%;%PYTHONPATH%
"%DIR%.venv\Scripts\python" -m reviewcopilot %*
