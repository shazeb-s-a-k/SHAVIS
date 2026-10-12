@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
title S.H.A.V.I.S. AI Assistant
echo =======================================================
echo         Launching S.H.A.V.I.S. Core Interface
echo =======================================================
echo.

IF EXIST ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
) ELSE (
    echo [!] Virtual environment (.venv) not found.
    echo Running setup.bat now...
    call setup.bat
    if errorlevel 1 exit /b 1
    call .venv\Scripts\activate.bat
)

echo [*] Starting SHAVIS runtime...
python main.py
if errorlevel 1 (
    echo.
    echo [!] SHAVIS exited with an error code. Check the console above.
    pause
)
