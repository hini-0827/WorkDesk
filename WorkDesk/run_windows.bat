@echo off
rem WorkDesk - run from source (first run installs packages)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [1/2] Creating Python environment...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo Python 3.10 or later is required. Install it from https://www.python.org/downloads/
        echo and check "Add python.exe to PATH" during installation.
        pause
        exit /b 1
    )
)
echo [2/2] Checking packages...
".venv\Scripts\python.exe" -m pip install -q --upgrade pip
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
if errorlevel 1 (
    echo Package installation failed. Check your internet connection.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" main.py
