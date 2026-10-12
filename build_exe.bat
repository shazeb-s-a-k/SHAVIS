@echo off
chcp 65001 >nul
title Build SHAVIS Standalone Executable
echo =======================================================
echo      Building SHAVIS Windows Standalone Bundle
echo =======================================================
echo.

IF EXIST ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
)

python build_exe.py
pause
