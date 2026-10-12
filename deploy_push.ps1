# PowerShell Git Sync & Push Script for SHAVIS
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host "       S.H.A.V.I.S. GitHub Sync and Deploy" -ForegroundColor Cyan
Write-Host "   Remote: https://github.com/shazeb-s-a-k/SHAVIS.git" -ForegroundColor DarkCyan
Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host ""

git branch -M main
git status --short

$msg = Read-Host "Enter commit message (Press Enter for default: 'Update and finalize SHAVIS')"
if ([string]::IsNullOrWhiteSpace($msg)) {
    $msg = "Update and finalize SHAVIS"
}

git add -A
git commit -m "$msg"
Write-Host "`n[*] Pushing to origin main..." -ForegroundColor Yellow
git push -u origin main

if ($LASTEXITCODE -eq 0) {
    Write-Host "`n[SUCCESS] Successfully pushed to https://github.com/shazeb-s-a-k/SHAVIS" -ForegroundColor Green
} else {
    Write-Host "`n[!] Push requires authentication or check connection." -ForegroundColor Red
}
