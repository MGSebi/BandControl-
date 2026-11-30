@echo off
setlocal
cd /d "%~dp0"
echo === BandControl Installation ===
echo.
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -c "import sys; assert sys.version_info >= (3, 11)" 2>nul
if errorlevel 1 (
  echo Python 3.11 oder neuer fehlt.
  echo Installiere es von https://www.python.org/downloads/ und setze den Haken bei "Add python.exe to PATH".
  pause
  exit /b 1
)
if not exist .venv (
  echo Erstelle Python-Umgebung ...
  %PY% -m venv .venv || goto :error
)
echo Installiere Pakete ...
.venv\Scripts\python -m pip install --upgrade pip -q
.venv\Scripts\python -m pip install -r requirements.txt || goto :error
echo.
echo Lade Realtek-Firmware (fuer Sticks wie TP-Link UB500 / ASUS USB-BT500) ...
.venv\Scripts\python -m bandcontrol firmware
echo.
echo Erstelle Desktop-Verknuepfung ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$w = New-Object -ComObject WScript.Shell; $s = $w.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\BandControl.lnk'); $s.TargetPath = '%CD%\.venv\Scripts\pythonw.exe'; $s.Arguments = [char]34 + '%CD%\BandControl.pyw' + [char]34; $s.WorkingDirectory = '%CD%'; $s.Save()"
echo.
echo Fertig! Naechste Schritte siehe ANLEITUNG.md:
echo   1. USB-Stick mit Zadig auf WinUSB umstellen
echo   2. BandControl auf dem Desktop starten
pause
exit /b 0
:error
echo Installation fehlgeschlagen.
pause
exit /b 1
