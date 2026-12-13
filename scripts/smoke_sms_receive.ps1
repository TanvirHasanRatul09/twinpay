param(
    [Parameter(Mandatory=$true)][string]$BaseUrl,
    [switch]$TrustedIngress,
    [switch]$AllowSyntheticPersistence
)
$ErrorActionPreference = 'Stop'
$base = $BaseUrl.TrimEnd('/')
$uri = [uri]$base
if ($uri.Scheme -ne 'https' -or $uri.AbsolutePath -ne '/' -or $uri.Query -or $uri.Fragment -or
    $uri.Host.EndsWith('.invalid')) { throw 'Use the configured public HTTPS origin, with no path or placeholder domain.' }
$receive = "$base/api/v1/applink/sms/receive"
function Post-Synthetic([string]$body) {
    try {
        $response = Invoke-WebRequest -Uri $receive -Method Post -ContentType 'application/json; charset=utf-8' -Body $body -TimeoutSec 20 -UseBasicParsing
        return @{ Status = [int]$response.StatusCode; Body = $response.Content }
    } catch [System.Net.WebException] {
        $httpResponse = $_.Exception.Response
        if ($null -eq $httpResponse) { throw 'TLS or network request failed.' }
        return @{ Status = [int]$httpResponse.StatusCode; Body = '' }
    }
}
$appId = $env:APPLINK_APPLICATION_ID
if (-not $appId -or $appId -notmatch '^APP_[0-9]+$') { throw 'Set APPLINK_APPLICATION_ID privately for this shell.' }
$id = 'SMOKE_' + [guid]::NewGuid().ToString('N')
$payload = @{ version='1.0'; applicationId=$appId; sourceAddress='tel:+8801700000000';
    message='SYNTHETIC INERT SMOKE'; requestId=$id; encoding='0' } | ConvertTo-Json -Compress
if ($TrustedIngress) {
    if (-not $AllowSyntheticPersistence) { throw 'Trusted mode writes synthetic inbound evidence; pass -AllowSyntheticPersistence explicitly.' }
    $first = Post-Synthetic $payload
    $again = Post-Synthetic $payload
    $bad = Post-Synthetic '{'
    $ok = $first.Status -eq 200 -and $again.Status -eq 200 -and $bad.Status -eq 422 -and
        ($first.Body | ConvertFrom-Json).statusCode -eq 'S1000' -and
        ($again.Body | ConvertFrom-Json).statusCode -eq 'S1000'
    Write-Output "trusted valid=$($first.Status) duplicate=$($again.Status) malformed=$($bad.Status) contract=$ok"
    if (-not $ok) { exit 1 }
} else {
    $untrusted = Post-Synthetic $payload
    Write-Output "untrusted status=$($untrusted.Status) rejected=$($untrusted.Status -eq 403)"
    if ($untrusted.Status -ne 403) { exit 1 }
}
