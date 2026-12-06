@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python not found. Install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" in the installer, then run this again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating project virtual environment...
  python -m venv .venv
  if errorlevel 1 goto fail
)

set "PROJECT_PYTHON=.venv\Scripts\python.exe"

echo [1/3] Installing pinned project and build dependencies...
"%PROJECT_PYTHON%" -m pip install --disable-pip-version-check -r requirements-dev.txt
if errorlevel 1 goto fail

echo [2/3] Building executable (this takes a few minutes)...
"%PROJECT_PYTHON%" -m PyInstaller --clean --noconfirm LankeshwaraReps.spec
if errorlevel 1 goto fail

echo [3/3] Copying runtime data and sample repertoire...
if not exist openings.json goto fail
copy /y openings.json dist\ >nul
if errorlevel 1 goto fail
if exist contoh_repertoar.pgn copy /y contoh_repertoar.pgn dist\ >nul

echo.
echo Done. Your application: dist\LankeshwaraReps.exe
pause
exit /b 0

:fail
echo.
echo Build failed. Copy the messages above and send them to me.
pause
exit /b 1
