@echo off
setlocal
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    python -m venv .venv
    if errorlevel 1 exit /b 1
    echo Installing Python dependencies...
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 exit /b 1
)

if not exist "frontend\dist\index.html" (
    echo Building React frontend...
    pushd frontend
    if not exist "node_modules" call npm install
    call npm run build
    if errorlevel 1 (
        popd
        exit /b 1
    )
    popd
)

echo Launching Eumbra Desktop App...
.venv\Scripts\python.exe eumbra.py %*
endlocal
