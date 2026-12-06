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

echo [1/3] Installing dependencies...
python -m pip install --upgrade pip
python -m pip install chess PySide6 pyinstaller
if errorlevel 1 goto fail

echo [2/3] Building executable (this takes a few minutes)...
python -m PyInstaller --onefile --windowed --noconfirm --name LankeshwaraReps lankeshwara_reps.py
if errorlevel 1 goto fail

echo [3/3] Copying sample repertoire...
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
