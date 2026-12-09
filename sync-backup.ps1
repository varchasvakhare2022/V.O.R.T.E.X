param(
    [string]$Message = "Backup local VORTEX state and data"
)
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

git add -A
$status = git status --porcelain
if (-not $status) {
    Write-Host "Nothing changed to back up." -ForegroundColor Yellow
    exit 0
}

git commit -m $Message
git push origin main
Write-Host "VORTEX code, local db.sqlite3, and biometric/memory data pushed to GitHub." -ForegroundColor Green
