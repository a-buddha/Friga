@echo off
setlocal
REM One-click build: produces a standalone Windows app at dist\Friga\Friga.exe
cd /d "%~dp0"

echo ============================================
echo    Building Friga (standalone .exe)
echo ============================================

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating virtual environment...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo ERROR: could not create a virtual environment.
        echo Make sure Python 3.10+ is installed and on PATH.
        pause
        exit /b 1
    )
) else (
    echo [1/4] Using existing .venv
)

set "PY=.venv\Scripts\python.exe"

echo [2/4] Installing dependencies...
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -r requirements.txt
"%PY%" -m pip install pyinstaller
if errorlevel 1 (
    echo ERROR: dependency install failed.
    pause
    exit /b 1
)

echo [3/4] Running PyInstaller (takes a few minutes; bundled/ is large)...
"%PY%" -m PyInstaller friga.spec --noconfirm
if errorlevel 1 (
    echo ERROR: build failed - see the output above.
    pause
    exit /b 1
)

echo.
echo [4/4] Done.
echo    Your app:  dist\Friga\Friga.exe
echo    Tip: right-click Friga.exe -^> Send to -^> Desktop (create shortcut)
echo.
pause
