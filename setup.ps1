$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

Write-Host "=== VORTEX Fresh Setup (Local SQLite + Face/Voice Guard) ===" -ForegroundColor Cyan

if (-not (Test-Path "backend\.venv\Scripts\python.exe")) {
    Write-Host "Creating Python virtual environment..."
    python -m venv backend\.venv
}

Write-Host "Installing backend dependencies..."
& backend\.venv\Scripts\python.exe -m pip install --upgrade pip
& backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

if (-not (Test-Path "backend\.env")) {
    Copy-Item "backend\.env.example" "backend\.env"
    Write-Host "Created backend\.env from .env.example (local SQLite mode)."
}

Push-Location backend
Write-Host "Running Django migrations on local db.sqlite3..."
& .\.venv\Scripts\python.exe manage.py migrate
Pop-Location

Push-Location frontend
Write-Host "Installing frontend packages..."
npm install
Write-Host "Building frontend production bundle..."
npm run build
Pop-Location

Write-Host ""
Write-Host "Setup complete! Start VORTEX anytime with:" -ForegroundColor Green
Write-Host "  cd frontend; npm run start"
