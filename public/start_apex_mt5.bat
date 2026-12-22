@echo off
setlocal
title APEX FX Intelligence - Live MT5 Signal Launcher
cd /d "%~dp0"

echo ========================================================
echo   APEX FX Intelligence - MetaTrader 5 Launcher
echo ========================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Install Python 3.12 from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH".
    echo.
    pause
    exit /b 1
)

python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required.
    python --version
    echo.
    pause
    exit /b 1
)

if not exist "apex_fx_improved.py" (
    echo [ERROR] apex_fx_improved.py was not found next to this launcher.
    echo Place start_apex_mt5.bat and apex_fx_improved.py in the same folder.
    echo.
    pause
    exit /b 1
)

echo Make sure MetaTrader 5 is open and logged in to your broker account.
echo Starting APEX FX Intelligence...
echo.
python "apex_fx_improved.py"
echo.
echo APEX FX Intelligence stopped.
pause
