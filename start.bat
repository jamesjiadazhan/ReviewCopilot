@echo off
REM One-command launcher for ReviewCopilot (Windows).
cd /d "%~dp0"
if not exist .venv (
  echo Creating virtual environment and installing dependencies (first run only)...
  python -m venv .venv
  .venv\Scripts\pip install -q -r requirements.txt
)
.venv\Scripts\python app.py %*
