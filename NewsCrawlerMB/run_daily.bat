@echo off
setlocal

cd /d "%~dp0"

if not exist "logs" mkdir logs

if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

for /f "tokens=1-3 delims=/ " %%a in ('date /t') do set RUN_DATE=%%a%%b%%c
set RUN_DATE=%RUN_DATE: =%

"%PYTHON_EXE%" main.py >> logs\run_%RUN_DATE%.log 2>&1
set "EXIT_CODE=%ERRORLEVEL%"

endlocal & exit /b %EXIT_CODE%

REM pause
