@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Pokemon TCG Print Studio

echo ============================================================
echo   Pokemon TCG Print Studio - local launcher
echo ============================================================
echo.

REM ---------------------------------------------------------------- 1) Python
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY goto :no_python
echo [1/4] Python 3.12+ found.

REM ---------------------------------------------------------- 2) Virtual env
if not exist ".venv\Scripts\python.exe" (
    echo [2/4] Creating virtual environment in .venv ...
    %PY% -m venv .venv
    if errorlevel 1 goto :venv_error
) else (
    echo [2/4] Virtual environment found.
)

set "VENV_PY=.venv\Scripts\python.exe"

REM --------------------------------------------------------- 3) Dependencies
for /f "usebackq delims=" %%H in (`%VENV_PY% -c "import hashlib,pathlib;print(hashlib.sha256(pathlib.Path('requirements.txt').read_bytes()).hexdigest())" 2^>nul`) do set "REQ_HASH=%%H"
set "OLD_HASH="
if exist ".venv\.deps_ok" set /p OLD_HASH=<".venv\.deps_ok"
if not "%REQ_HASH%"=="%OLD_HASH%" (
    echo [3/4] Installing dependencies from requirements.txt ...
    "%VENV_PY%" -m pip install --disable-pip-version-check --upgrade pip >nul 2>nul
    "%VENV_PY%" -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 goto :pip_error
    >".venv\.deps_ok" echo %REQ_HASH%
) else (
    echo [3/4] Dependencies already installed.
)

REM ------------------------------------------------------- 4) Init SQLite
echo [4/4] Initialising local SQLite database...
"%VENV_PY%" -m app.init_db
if errorlevel 1 goto :init_error

echo.
echo Starting local server at http://127.0.0.1:8000 (loopback only).
echo The browser will open automatically. Press Ctrl+C or run stop.bat to stop.
echo.
"%VENV_PY%" -m app.launch %*
if errorlevel 1 goto :run_error
goto :eof

:no_python
echo.
echo [ERROR] Python 3.12 or newer was not found.
echo         Install Python from https://www.python.org/downloads/ and tick
echo         "Add python.exe to PATH", then run start.bat again.
echo.
pause
exit /b 1

:venv_error
echo.
echo [ERROR] Could not create the virtual environment (.venv).
echo         Make sure the project folder is writable and Python's venv module is installed.
echo.
pause
exit /b 1

:pip_error
echo.
echo [ERROR] Failed to install dependencies from requirements.txt.
echo         Check your internet connection (or proxy), then run start.bat again.
echo         Manual command: .venv\Scripts\python.exe -m pip install -r requirements.txt
echo.
pause
exit /b 1

:init_error
echo.
echo [ERROR] Failed to initialise the SQLite database (data\pokeprint.db).
echo         Check that the data folder is writable and not locked by another program.
echo.
pause
exit /b 1

:run_error
echo.
echo [ERROR] The local server exited with an error. Read the message above for the reason.
echo         Common causes: port 8000 already in use, or a broken Python installation.
echo         Run stop.bat if a previous instance is still running.
echo.
pause
exit /b 1
