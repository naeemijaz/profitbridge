@echo off
REM Runs every test against a stand-in Groww server. Nothing touches your real account.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" ( echo Run setup.bat first. & pause & exit /b 1 )
".venv\Scripts\python.exe" tests\run_all.py
pause
