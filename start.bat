@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
title S.H.A.V.I.S. AI Assistant
echo =======================================================
echo         Launching S.H.A.V.I.S. Core Interface
echo =======================================================
echo.

set "PY_EXE="

if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
) else if exist "..\.venv\Scripts\python.exe" (
    set "PY_EXE=..\.venv\Scripts\python.exe"
) else if exist "..\..\.venv\Scripts\python.exe" (
    set "PY_EXE=..\..\.venv\Scripts\python.exe"
) else if exist "..\..\..\.venv\Scripts\python.exe" (
    set "PY_EXE=..\..\..\.venv\Scripts\python.exe"
) else if exist "venv\Scripts\python.exe" (
    set "PY_EXE=venv\Scripts\python.exe"
) else if exist "..\venv\Scripts\python.exe" (
    set "PY_EXE=..\venv\Scripts\python.exe"
) else (
    set "PY_EXE=python.exe"
)

echo [*] Python runtime: %PY_EXE%
echo [*] Starting SHAVIS...
"%PY_EXE%" main.py
if errorlevel 1 (
    echo.
    echo [!] SHAVIS exited with an error code. Check the console above.
    pause
)
