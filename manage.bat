@echo off
REM Shortcut for:  python artisan.py <command>
REM Examples:  manage.bat country IN   manage.bat groww --api-key K --api-secret S
REM            manage.bat login        manage.bat status        manage.bat tools
REM            manage.bat test --symbol AAPL --side buy --qty 1
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" ( echo Run setup.bat first. & pause & exit /b 1 )
".venv\Scripts\python.exe" artisan.py %*
