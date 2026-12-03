@echo off
REM One-time setup: creates .venv and installs the Python packages.
cd /d "%~dp0"

REM Python 3.15 is too new: some packages (rpds-py, pydantic-core) have no Windows build for it yet.
REM So use 3.13 first, then 3.12, 3.11, 3.14.
set "PY="
for %%V in (3.13 3.12 3.11 3.14) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>nul && set "PY=py -%%V"
    )
)
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY goto nopython

%PY% -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)"
if errorlevel 1 goto badversion

REM An old .venv made with an unsupported Python is replaced.
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)"
    if errorlevel 1 (
        echo The old .venv uses an unsupported Python. Making a new one...
        rmdir /s /q .venv
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment with:
    %PY% --version
    %PY% -m venv .venv
    if errorlevel 1 ( echo Could not create .venv & pause & exit /b 1 )
)

echo Installing packages. Slow internet is OK, it waits and retries...
".venv\Scripts\python.exe" -m pip install --upgrade pip --timeout 60 --retries 10
".venv\Scripts\python.exe" -m pip install -r requirements.txt --timeout 60 --retries 10
if errorlevel 1 goto pipfailed

if not exist "storage\data" mkdir "storage\data"
if not exist "storage\logs" mkdir "storage\logs"

if exist ".env" goto envdone
copy ".env.example" ".env" >nul
echo Created .env. Run start.bat, then create your account on the page that opens.
:envdone

echo.
echo Setup done.
echo Next:  start.bat                 (run the bridge, then create your account)
echo        manage.bat country IN     (India / Groww)   or   manage.bat country US  (Robinhood)
echo        manage.bat status         (check the broker connection)
pause
exit /b 0

:nopython
echo Python was not found.
echo Install Python 3.12 or 3.13 from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" during install, then run setup.bat again.
pause
exit /b 1

:badversion
echo This Python is not supported:
%PY% --version
echo Install Python 3.12 or 3.13 from https://www.python.org/downloads/ (you can keep the other one),
echo then run setup.bat again.
pause
exit /b 1

:pipfailed
echo.
echo Package install failed. Check your internet connection and run setup.bat again.
echo If it still fails, copy the red error lines above and send them.
pause
exit /b 1
