@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ======================================================
echo   DualSense Agent Controller - One-Click Installer
echo ======================================================
echo.
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.11+ not found. Please install Python from https://www.python.org/
    pause
    exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
    echo [1/2] Creating virtual environment (.venv)...
    python -m venv .venv
)
echo [2/2] Installing lightweight dependencies (hidapi, pystray, pillow)...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
echo.
echo [DONE] Installation complete!
echo Double-click "打开设置中心.bat" or "启动手柄适配Agent.bat" to start.
pause
