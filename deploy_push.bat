@echo off
chcp 65001 >nul
title SHAVIS - Push to GitHub
echo =======================================================
echo        S.H.A.V.I.S. GitHub Sync and Deploy
echo    Remote: https://github.com/shazeb-s-a-k/SHAVIS.git
echo =======================================================
echo.

echo [*] Checking Git branch...
git branch -M main

echo [*] Checking Git status...
git status --short

echo.
set /p COMMIT_MSG="Enter commit message (Press Enter for default: 'Update and finalize SHAVIS'): "
if "%COMMIT_MSG%"=="" set COMMIT_MSG=Update and finalize SHAVIS

echo.
echo [*] Staging all files...
git add -A

echo [*] Committing changes...
git commit -m "%COMMIT_MSG%"

echo.
echo [*] Pushing to origin main...
echo (If prompted, log in with your GitHub credentials or Personal Access Token)
git push -u origin main

if errorlevel 1 (
    echo.
    echo [!] Push failed or requires authentication.
    echo Tips:
    echo 1. Generate a Personal Access Token on GitHub (Settings - Developer settings - Personal access tokens).
    echo 2. Use the token as your password when prompted.
) else (
    echo.
    echo =======================================================
    echo [SUCCESS] SHAVIS pushed successfully to GitHub!
    echo Repository: https://github.com/shazeb-s-a-k/SHAVIS
    echo =======================================================
)

pause
