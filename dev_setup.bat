@echo off
setlocal
cd /d "%~dp0"
echo === BandControl - Entwicklungsumgebung einrichten ===
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -c "import sys; assert sys.version_info >= (3, 11)" 2>nul
if errorlevel 1 (
  echo Python 3.11 oder neuer fehlt: winget install Python.Python.3.14
  pause
  exit /b 1
)
if not exist .venv (
  echo Erstelle .venv ...
  %PY% -m venv .venv || goto :error
)
.venv\Scripts\python -m pip install -q --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt || goto :error
echo.
echo Realtek-Firmware (fuer den Start aus dem Quellcode) ...
.venv\Scripts\python -m bandcontrol firmware build\firmware
echo.
echo Tests ...
.venv\Scripts\python -m pytest -q tests || goto :error
echo.
echo Fertig. Starten:   .venv\Scripts\python BandControl.pyw -v
echo Installer bauen:  build.bat
pause
exit /b 0
:error
echo Fehlgeschlagen.
pause
exit /b 1
