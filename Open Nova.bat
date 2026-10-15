@echo off
rem Starts Nova in the background (no console window) using the project's virtualenv.
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" "Nova.pyw"
