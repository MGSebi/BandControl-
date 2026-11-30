@echo off
rem Baut den Installer dist\BandControl-Setup-<Version>.exe (Python 3.11+ noetig).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0packaging\build.ps1" %*
pause
