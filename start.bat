@echo off
REM One-command launcher for ReviewCopilot (Windows).
cd /d "%~dp0"
if not exist .venv (
  echo Creating virtual environment (first run only)...
  python -m venv .venv
)
echo Checking dependencies...
.venv\Scripts\pip install -q -r requirements.txt
.venv\Scripts\python app.py %*
