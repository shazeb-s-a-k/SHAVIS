@echo off
chcp 65001 >nul
title Build SHAVIS Standalone Executable
echo =======================================================
echo      Building SHAVIS Windows Standalone Bundle
echo =======================================================
echo.

cd /d "%~dp0"

IF EXIST "..\.venv\Scripts\python.exe" (
    echo [*] Using project virtual environment: ..\.venv
    "..\.venv\Scripts\python.exe" build_exe.py
) ELSE IF EXIST ".venv\Scripts\python.exe" (
    echo [*] Using local virtual environment: .venv
    ".venv\Scripts\python.exe" build_exe.py
) ELSE (
    echo [*] Using system Python...
    python build_exe.py
)

echo.
echo Build script finished.
pause
