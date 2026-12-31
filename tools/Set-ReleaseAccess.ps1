# Run in a private Windows PowerShell terminal under the same Windows account as Codex.
# Only copy the requested token while its prompt is active.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
if ($env:OS -ne "Windows_NT") { throw "Requires Windows DPAPI" }
$root = Split-Path -Parent $PSScriptRoot
$privateDir = Join-Path $root ".private"
$target = Join-Path $privateDir "release-access.xml"
git -C $root check-ignore -q -- .private/release-access.xml
if ($LASTEXITCODE -ne 0) { throw "Private folder is not ignored by Git" }
[void][IO.Directory]::CreateDirectory($privateDir)
if (Test-Path -LiteralPath $target) {
    $old = Import-Clixml -LiteralPath $target
    foreach ($name in @("Render","Vercel")) {
        if ([Net.NetworkCredential]::new("",$old[$name]).Password -ne [string][char]22) {
            throw "Existing credential detected. Nothing overwritten."
        }
    }
}
$values = @{}
$checks = [ordered]@{Render="https://api.render.com/v1/services?limit=1"; Vercel="https://api.vercel.com/v9/projects?limit=1"}
foreach ($service in $checks.Keys) {
    do {
        [void](Read-Host "Copy ONLY the $service token now. Return here and press Enter without pasting")
        $token = [string](Get-Clipboard -Raw)
        $token = $token.Trim()
        $valid = $token -cmatch '^[A-Za-z0-9_.=-]{16,512}$'
        if (-not $valid) { Write-Warning "Clipboard does not contain a token. Copy again or press Ctrl+C to cancel." }
    } until ($valid)
    try {
        $null = Invoke-RestMethod -Method Get -Uri $checks[$service] -MaximumRedirection 0 -Headers @{Authorization="Bearer $token"} -TimeoutSec 25
        $values[$service] = ConvertTo-SecureString -String $token -AsPlainText -Force
    } catch {
        $status = $_.Exception.Response.StatusCode
        throw "$service verification failed ($status). Nothing saved. Share only this status, never the token."
    } finally {
        $token = $null
    }
    Write-Host "$service authenticated."
}
$temp = Join-Path $privateDir ("release-" + [Guid]::NewGuid().ToString("N") + ".xml")
$values | Export-Clixml -LiteralPath $temp -NoClobber
$verified = Import-Clixml -LiteralPath $temp
foreach ($service in $checks.Keys) {
    if ($verified[$service] -isnot [Security.SecureString] -or $verified[$service].Length -ne $values[$service].Length) {
        throw "Failed local encryption check"
    }
}
if (Test-Path -LiteralPath $target) {
    [IO.File]::Replace($temp,$target,($temp+".invalid"))
} else {
    [IO.File]::Move($temp,$target)
}
Write-Host "Both providers verified and access encrypted. Clear the clipboard and clipboard history now."
