@echo off
REM Double-click to launch Friga without a terminal (uses the project's .venv).
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo No .venv found yet. Run build.bat once first, or create the venv:
    echo     py -3 -m venv .venv
    echo     .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" main.py
