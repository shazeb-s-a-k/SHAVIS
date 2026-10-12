@echo off
echo ==============================================
echo Installing S.H.A.V.I.S. Dependencies (Windows)
echo ==============================================
echo.

IF NOT EXIST ".venv" (
    echo Creating Virtual Environment...
    python -m venv .venv
)

echo Activating Virtual Environment...
call .venv\Scripts\activate.bat

echo Installing requirements...
python -m pip install --upgrade pip
pip install -r requirements.txt

echo.
echo Setup Complete! You can now run start.bat
pause
