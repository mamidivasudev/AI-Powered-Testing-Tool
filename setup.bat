@echo off
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python 3.11+ was not found on PATH.
    goto fail
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv .venv || goto fail
)

echo Installing Python dependencies...
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto fail

echo Installing Playwright Chromium...
.venv\Scripts\python.exe -m playwright install chromium || goto fail

echo Creating storage directories...
if not exist "storage\screenshots" mkdir "storage\screenshots"
if not exist "storage\reports" mkdir "storage\reports"
if not exist "storage\logs" mkdir "storage\logs"
if not exist "storage\traces" mkdir "storage\traces"
if not exist ".env" copy ".env.example" ".env" >nul

echo Setup complete. Run start.bat to launch RecordOnce AI.
pause
exit /b 0

:fail
echo Setup failed. Review the error messages above.
pause
exit /b 1
