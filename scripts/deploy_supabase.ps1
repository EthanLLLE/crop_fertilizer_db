$ErrorActionPreference = "Stop"

$UsePyLauncher = $false
$PythonReady = $false

if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 --version *> $null
    if ($LASTEXITCODE -eq 0) {
        $UsePyLauncher = $true
        $PythonReady = $true
    }
}

if (-not $PythonReady -and (Get-Command python -ErrorAction SilentlyContinue)) {
    & python --version *> $null
    if ($LASTEXITCODE -eq 0) {
        $PythonReady = $true
    }
}

if (-not $PythonReady) {
    Write-Host "ERROR: Python 3 is not installed or is not available in PATH."
    Write-Host "Install Python from https://www.python.org/downloads/windows/"
    Write-Host "Then close PowerShell, open it again, and rerun this script."
    exit 1
}

if (-not (Test-Path ".env")) {
    Write-Host "ERROR: .env was not found. Copy .env.example to .env and add the Supabase connection string."
    exit 1
}

if (-not (Test-Path ".venv")) {
    if ($UsePyLauncher) {
        & py -3 -m venv .venv
    } else {
        & python -m venv .venv
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "ERROR: Failed to create the Python virtual environment."
        exit $LASTEXITCODE
    }
}

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    Write-Host "ERROR: .venv was not created correctly. Delete .venv and rerun the script."
    exit 1
}

& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe src\import_postgres.py

Write-Host "Supabase deployment completed. Run database\verify.sql in the Supabase SQL Editor."
Write-Host "For MaiAgent later, run scripts\prepare_maiagent_connection.ps1."
