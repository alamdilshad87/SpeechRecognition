@echo off
rem Starts Flow in the background, with no window. Messages go to flow.log.
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
)
start "" .venv\Scripts\pythonw main.py
