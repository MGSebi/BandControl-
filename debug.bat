@echo off
cd /d "%~dp0"
rem Startet BandControl mit Konsole und ausfuehrlichem Protokoll (zur Fehlersuche).
.venv\Scripts\python BandControl.pyw --verbose
pause
