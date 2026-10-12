@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
echo =======================================================
echo     S.H.A.V.I.S. - Production Environment Setup
echo =======================================================
echo.

IF NOT EXIST ".venv" (
    echo [*] Creating virtual environment (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment. Ensure Python 3.10+ is installed and on PATH.
        pause
        exit /b 1
    )
)

echo [*] Activating virtual environment...
call .venv\Scripts\activate.bat

echo [*] Upgrading pip and packaging utilities...
python -m pip install --upgrade pip setuptools wheel --quiet

echo [*] Installing production dependencies from requirements.txt...
pip install -r requirements.txt

echo.
echo =======================================================
echo [SUCCESS] Environment setup complete!
echo Launch SHAVIS at any time by double-clicking 'start.bat'
echo =======================================================
pause
