@echo off
echo Starting S.H.A.V.I.S. AI Assistant...
IF EXIST ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
) ELSE (
    echo WARNING: Virtual environment not found. Please run setup.bat first.
)
python main.py
pause
