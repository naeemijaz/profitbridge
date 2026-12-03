@echo off
REM Starts the webhook server (http://127.0.0.1:8000). Close this window to stop it.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" ( echo Run setup.bat first. & pause & exit /b 1 )
".venv\Scripts\python.exe" serve.py
pause
