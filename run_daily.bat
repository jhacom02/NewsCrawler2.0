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

"%PYTHON_EXE%" tools\validation_daily.py
set "EXIT_CODE=%ERRORLEVEL%"

powershell.exe -NoProfile -File "%~dp0sync_google_drive.ps1"
if errorlevel 1 (
    echo [WARN] Google Drive local copy did not finish. Crawler exit is unchanged.
)

endlocal & exit /b %EXIT_CODE%
