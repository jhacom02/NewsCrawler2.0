@echo off
setlocal

cd /d "%~dp0"

if not exist "logs" mkdir logs
if not exist "output_json" mkdir output_json
if not exist "output_excel" mkdir output_excel

if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

"%PYTHON_EXE%" main.py
set "EXIT_CODE=%ERRORLEVEL%"

endlocal & exit /b %EXIT_CODE%
