# Start CodeGraph AI as one server on http://127.0.0.1:8000
# Usage:  powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1 [-Build]
param([switch]$Build)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root "backend\.venv\Scripts\python.exe"
$frontend = Join-Path $root "frontend"

if (-not (Test-Path $python)) {
    throw "Python environment not found at $python. Follow docs\PHASE_1.md."
}

# Keep temporary files and caches inside the project.
$cache = Join-Path $root ".cache"
New-Item -ItemType Directory -Force (Join-Path $cache "tmp") | Out-Null
$env:TEMP = Join-Path $cache "tmp"
$env:TMP = $env:TEMP
$env:npm_config_cache = Join-Path $cache "npm"

if ($Build -or -not (Test-Path (Join-Path $frontend "dist\index.html"))) {
    if (-not (Test-Path (Join-Path $frontend "node_modules"))) {
        throw "Frontend packages are missing. Run 'npm ci' in $frontend."
    }
    Push-Location $frontend
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "The frontend build failed." }
    }
    finally { Pop-Location }
}

Write-Host "Open http://127.0.0.1:8000  (press Ctrl+C here to stop)"
Push-Location (Join-Path $root "backend")
try { & $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 }
finally { Pop-Location }
