$ErrorActionPreference = "Stop"

if (-not (Test-Path ".env")) {
    Write-Host "ERROR: .env was not found. Complete the Supabase setup first."
    exit 1
}

if (-not (Test-Path ".venv")) {
    Write-Host "ERROR: .venv was not found. Run scripts\deploy_supabase.ps1 first."
    exit 1
}

& .\.venv\Scripts\python.exe src\configure_maiagent_reader.py
