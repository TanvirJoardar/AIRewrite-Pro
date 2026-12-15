@echo off
REM ===== Builds dist\AIRewrite\AIRewrite.exe (and the installer if Inno Setup is installed) =====
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 py -3 -m venv .venv
  if errorlevel 1 goto :err
)
call .venv\Scripts\activate.bat
if errorlevel 1 goto :err
python -m pip install -q --upgrade pip || goto :err
python -m pip install -q -r requirements-dev.txt || goto :err
python tools\make_icon.py || goto :err
python -m pytest -q || goto :err
python -m PyInstaller --noconfirm --clean --windowed --name AIRewrite --icon assets\icon.ico ^
  --collect-submodules keyring.backends ^
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick ^
  --exclude-module PySide6.Qt3DCore --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtPdf ^
  run.py || goto :err
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if defined ISCC (
  "%ISCC%" installer\AIRewrite.iss || goto :err
  echo Installer: installer\Output\AIRewrite-Setup.exe
) else (
  echo Inno Setup 6 or 7 not found - skipped installer. Get it from https://jrsoftware.org/isinfo.php
)
echo Done: dist\AIRewrite\AIRewrite.exe
exit /b 0
:err
echo BUILD FAILED
exit /b 1
