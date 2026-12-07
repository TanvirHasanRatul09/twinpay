# Run from your own PowerShell terminal with Docker Desktop's Linux engine running.
# Uses a disposable local database; never touches Supabase or prints database credentials.
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
$composePath = Join-Path $projectRoot 'compose.verification.yaml'
$reportPath = Join-Path $projectRoot 'docs\verification\module5-results.json'
$projectName = 'twinpay-verify-' + [Guid]::NewGuid().ToString('N').Substring(0,12)
$previousPassword = $env:TWINPAY_VERIFY_DB_PASSWORD
$previousTestUrl = $env:TEST_DATABASE_URL
$started = $false
$testExit = 1
if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Project virtual environment missing. Follow README dependency setup first.' }
New-Item -ItemType Directory -Path (Split-Path -Parent $reportPath) -Force | Out-Null
@{scope='module_5';run_id=$projectName;status='started';module5_database_verified=$false} | ConvertTo-Json | Set-Content -LiteralPath $reportPath
try {
    $dockerEngine = & docker info --format '{{.OSType}}' 2>$null
    if ($LASTEXITCODE -ne 0 -or $dockerEngine -ne 'linux') { throw 'Open Docker Desktop and wait for the Linux engine to report running, then rerun this script.' }
    $env:TWINPAY_VERIFY_DB_PASSWORD = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')
    $started = $true
    & docker compose -f $composePath -p $projectName up -d --wait --wait-timeout 90
    if ($LASTEXITCODE -ne 0) { throw 'Disposable PostgreSQL did not start. Check Docker Desktop and retry.' }
    $portOutput = & docker compose -f $composePath -p $projectName port postgres 5432
    if ($LASTEXITCODE -ne 0) { throw 'Could not locate the disposable database port.' }
    if ($portOutput -notmatch '^127[.]0[.]0[.]1:(\d+)$') { throw 'Database was not bound to the expected loopback address.' }
    $localPort = $Matches[1]
    $env:TEST_DATABASE_URL = 'postgresql+psycopg://postgres:' + $env:TWINPAY_VERIFY_DB_PASSWORD + '@localhost:' + $localPort + '/twinpay_test'
    Push-Location (Join-Path $projectRoot 'backend')
    try {
        & $pythonPath -m pytest -q -p no:cacheprovider -p app.verification_reporter --require-module5-database --verification-summary $reportPath --verification-run-id $projectName
        $testExit = $LASTEXITCODE
    } finally { Pop-Location }
    if ($testExit -ne 0) { throw 'Verification did not pass. Share the test summary/error without private settings.' }
    Write-Output 'Module 5 verification passed, including PostgreSQL acceptance tests. Summary: docs/verification/module5-results.json'
} finally {
    if ($started -and $projectName -match '^twinpay-verify-[a-f0-9]{12}$') {
        & docker compose -f $composePath -p $projectName down --volumes --remove-orphans 2>$null | Out-Null
    }
    $latestReport = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
    if ($latestReport.status -eq 'started') {
        @{scope='module_5';run_id=$projectName;status='environment_blocked';module5_database_verified=$false} | ConvertTo-Json | Set-Content -LiteralPath $reportPath
    }
    $env:TWINPAY_VERIFY_DB_PASSWORD = $previousPassword
    $env:TEST_DATABASE_URL = $previousTestUrl
}
