@echo off
rem WorkDesk - build a single WorkDesk.exe file (output: dist\WorkDesk.exe)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo Python 3.10 or later is required: https://www.python.org/downloads/
        pause
        exit /b 1
    )
)
".venv\Scripts\python.exe" -m pip install -q --upgrade pip
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt pyinstaller
if errorlevel 1 (
    echo Package installation failed. Check your internet connection.
    pause
    exit /b 1
)
echo Running tests...
".venv\Scripts\python.exe" -m unittest discover -s tests -q
if errorlevel 1 (
    echo Tests failed. Build stopped.
    pause
    exit /b 1
)
echo Building WorkDesk.exe (takes a few minutes)...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name WorkDesk main.py
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)
echo.
echo Done: %~dp0dist\WorkDesk.exe
explorer "%~dp0dist"
pause
