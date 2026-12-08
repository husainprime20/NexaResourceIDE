@echo off
REM NexaResource IDE - Windows exe build (double-click or run from cmd)
cd /d "%~dp0"
setlocal

echo [NexaResource IDE] Creating venv and installing dependencies...
if not exist venv (
    python -m venv venv || py -m venv venv || (echo Python not found. Install Python 3.9+ and re-run. & pause & exit /b 1)
)
call venv\Scripts\activate.bat

python -m pip install --upgrade pip || exit /b 1
python -m pip install pywebview pefile pyelftools zstandard pyinstaller || exit /b 1

echo [NexaResource IDE] Building NexaResourceIDE.exe (onefile, windowed)...
python -m PyInstaller --noconfirm --clean NexaResourceIDE.spec || exit /b 1

echo.
echo Done. Output: dist\NexaResourceIDE.exe
explorer dist
pause
