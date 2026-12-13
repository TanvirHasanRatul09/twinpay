param()
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Local .venv Python is required.' }
if (-not $env:TEST_DATABASE_URL) { throw 'Set TEST_DATABASE_URL to a clean, isolated loopback PostgreSQL database ending _test.' }
Push-Location (Join-Path $root 'backend')
try {
    & $python -m pytest tests/test_sms_receive.py tests/test_notifications_postgres.py -q -rs
    if ($LASTEXITCODE -ne 0) { throw 'SMS Module 2 local tests failed.' }
} finally { Pop-Location }
