# One-command build & start for Lumi (Backend + built Frontend)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "==> 1/3 Checking Backend virtual environment..." -ForegroundColor Cyan
Set-Location "$Root\Backend"
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    python -m venv .venv
    .\.venv\Scripts\pip.exe install -e ".[dev]"
}
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created Backend\.env from .env.example — check ASSISTANT_API_TOKEN." -ForegroundColor Yellow
}

Write-Host "==> 2/3 Building Frontend (frontend/dist)..." -ForegroundColor Cyan
Set-Location "$Root\frontend"
if (-not (Test-Path "node_modules")) {
    npm install
}
npm run build

Write-Host "==> 3/3 Starting Lumi at http://127.0.0.1:8000 ..." -ForegroundColor Green
Set-Location "$Root\Backend"
$env:PYTHONPATH = "src"
.\.venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8000
