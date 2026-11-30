@echo off
cd /d "%~dp0"
rem Zeigt alle USB-Bluetooth-Geraete, die Bumble sieht (zur Fehlersuche bei Zadig).
.venv\Scripts\python -m bandcontrol usb
pause
