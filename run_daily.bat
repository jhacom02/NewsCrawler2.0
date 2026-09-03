@echo off
setlocal

cd /d "%~dp0"

if not exist "logs" mkdir logs
if not exist "output_json" mkdir output_json
if not exist "output_excel" mkdir output_excel

if not exist ".venv\Scripts\python.exe" (
    echo [INFO] .venv not found. Creating virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create venv.
        exit /b 1
    )
    echo [INFO] Installing dependencies...
    call .venv\Scripts\pip.exe install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] pip install failed.
        exit /b 1
    )
)
set "PYTHON_EXE=.venv\Scripts\python.exe"

"%PYTHON_EXE%" main.py
set "EXIT_CODE=%ERRORLEVEL%"

endlocal & exit /b %EXIT_CODE%
