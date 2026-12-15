@echo off
setlocal
title AI Rewrite - Development
cd /d "%~dp0"
echo Preparing AI Rewrite...
if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  py -3.12 -m venv .venv
  if errorlevel 1 py -3 -m venv .venv
  if errorlevel 1 goto :err
)
call .venv\Scripts\activate.bat
if errorlevel 1 goto :err
echo Installing required packages...
python -m pip install -q -r requirements.txt
if errorlevel 1 goto :err
echo Packages ready.
echo.
echo Starting AI Rewrite. Its settings window should open; the app then runs in the system tray.
echo You can minimize this console, but leave it open while the app is running.
echo.
python run.py
if errorlevel 1 goto :err
echo AI Rewrite has exited.
pause
exit /b 0

:err
echo.
echo ERROR: AI Rewrite could not be started. Review the error above.
pause
exit /b 1
