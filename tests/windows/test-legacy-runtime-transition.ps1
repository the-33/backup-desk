param([Parameter(Mandatory=$true)][string]$Distribution)
$ErrorActionPreference='Stop'
# No download, no elevation, no real backup. The impossible requirement and a provisioning stub
# exercise the actual legacy helper's 5-second rollback using the production launcher.
$root=Join-Path $env:LOCALAPPDATA 'BackupDesk'
$work=Join-Path $root ('ci-legacy-'+[guid]::NewGuid().ToString('N'))
$app=Join-Path $root 'App'
$stage=Join-Path $work 'App'
$settings=Join-Path $root 'updates.json'
$sentinel=Join-Path $work 'old-settings.json'
if (Test-Path -LiteralPath $app) { throw 'Fixture requires an uninstalled disposable runner' }

if (Get-Process -Name BackupDesk,BackupDesk-core,RodajeBackup -ErrorAction SilentlyContinue) { throw 'Unexpected running Backup Desk' }
try {
    New-Item -ItemType Directory -Force -Path $app,$stage | Out-Null
    if (Test-Path -LiteralPath $settings) { Copy-Item -LiteralPath $settings -Destination $sentinel }
    '{"repo":"example/repo","enabled":true}' | Set-Content -LiteralPath $settings -Encoding ascii
    # Tiny old application that exits immediately when restarted after rollback.
    $fixture=Join-Path $work 'Old.cs'
    'internal static class Old { static int Main() { return 0; } }' | Set-Content -LiteralPath $fixture -Encoding ascii
    $csc=Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    & $csc /nologo /target:winexe /platform:x64 "/out:$app/BackupDesk.exe" $fixture
    if ($LASTEXITCODE -ne 0) { throw 'Could not compile rollback fixture' }
    '1.4.2' | Set-Content -LiteralPath (Join-Path $app 'VERSION') -Encoding ascii
    $oldHash=(Get-FileHash (Join-Path $app 'BackupDesk.exe')).Hash
    Copy-Item (Join-Path $Distribution 'BackupDesk.exe') $stage
    '1.4.4' | Set-Content -LiteralPath (Join-Path $stage 'VERSION') -Encoding ascii
    $req=Get-Content (Join-Path $Distribution 'RUNTIME-REQUIREMENTS.json') -Raw | ConvertFrom-Json
    $req.required_files.'msvcp140.dll'='14.9999.9999.9999'
    $req | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath (Join-Path $stage 'RUNTIME-REQUIREMENTS.json') -Encoding ascii
    Copy-Item (Join-Path $Distribution 'check-runtime.ps1') $stage
    # The detached process deliberately does not install anything. It proves it can execute
    # independently of App while the old updater renames the failed application.
    @'
param([switch]$Deferred,[string]$ApplicationRoot,[string]$ExpectedVersion)
Start-Sleep -Seconds 2
$root=Split-Path -Parent $ApplicationRoot
$old=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'updates-original.json') -Raw | ConvertFrom-Json
$paused=Get-Content -LiteralPath (Join-Path $root 'updates.json') -Raw | ConvertFrom-Json
if ($old.enabled -and -not $paused.enabled -and $paused.repo -eq $old.repo) {
    'provisioning requested; updates paused' | Set-Content -LiteralPath (Join-Path $ApplicationRoot 'ci-runtime-bootstrap.txt')
}
Set-Location -LiteralPath $root
[Environment]::CurrentDirectory=$root
Remove-Item -LiteralPath $PSScriptRoot -Recurse -Force -ErrorAction SilentlyContinue
'@ | Set-Content -LiteralPath (Join-Path $stage 'ensure-runtime.ps1') -Encoding ascii
    # Use a PID that cannot correspond to an actual process; the helper will skip waiting.
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'legacy-apply-142.ps1') -ParentPid 2147483647 -Root $root -Work $work
    if ((Get-Content (Join-Path $app 'VERSION') -Raw).Trim() -ne '1.4.2') { throw 'Legacy version was not restored' }
    if ((Get-FileHash (Join-Path $app 'BackupDesk.exe')).Hash -ne $oldHash) { throw 'Legacy binary was not restored' }
    if (-not (Test-Path (Join-Path $work 'failed-App/BackupDesk.exe'))) { throw 'Legacy helper did not preserve failed stage' }
    $limit=(Get-Date).AddSeconds(15)
    while (-not (Test-Path (Join-Path $app 'ci-runtime-bootstrap.txt')) -and (Get-Date) -lt $limit) { Start-Sleep -Milliseconds 250 }
    if (-not (Test-Path (Join-Path $app 'ci-runtime-bootstrap.txt'))) { throw 'Detached prerequisite task did not run' }
    if ((Get-Content -LiteralPath $settings -Raw | ConvertFrom-Json).enabled) { throw 'Automatic polling was not paused during provisioning' }
    # Run the real provisioning script against the already-ready CI system to exercise preference restoration.
    $provision=Join-Path $work 'restore-preference'
    New-Item -ItemType Directory -Path $provision | Out-Null
    foreach ($name in @('check-runtime.ps1','ensure-runtime.ps1','RUNTIME-REQUIREMENTS.json')) {
        Copy-Item (Join-Path $Distribution $name) $provision
    }
    '{"repo":"example/repo","enabled":true}' | Set-Content -LiteralPath (Join-Path $provision 'updates-original.json') -Encoding ascii
    Copy-Item -LiteralPath $settings -Destination (Join-Path $provision 'updates-paused.json')
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $provision 'ensure-runtime.ps1') -Deferred
    if ($LASTEXITCODE -ne 0) {
        Get-Content -LiteralPath (Join-Path $root 'runtime-install.log') -Tail 30
        throw 'Ready prerequisite or preference restoration did not complete'
    }
    $restored=Get-Content -LiteralPath $settings -Raw | ConvertFrom-Json
    if (-not $restored.enabled -or $restored.repo -ne 'example/repo') {
        Get-Content -LiteralPath (Join-Path $root 'runtime-install.log') -Tail 30
        throw 'Automatic polling preference not restored'
    }
    if ((Get-FileHash -LiteralPath $settings).Hash -ne (Get-FileHash -LiteralPath (Join-Path $provision 'updates-original.json')).Hash) { throw 'Original settings bytes not restored' }
    # User edits take precedence over the stored paused value.
    '{"repo":"different/repo","enabled":false}' | Set-Content -LiteralPath $settings -Encoding ascii
    $changedHash=(Get-FileHash -LiteralPath $settings).Hash
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $provision 'ensure-runtime.ps1') -Deferred
    if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $settings).Hash -ne $changedHash) { throw 'User preference was overwritten' }
    # If the settings file was originally absent, restore the defaults by removing only our paused value.
    Copy-Item -LiteralPath (Join-Path $provision 'updates-paused.json') -Destination $settings -Force
    New-Item -ItemType File -Path (Join-Path $provision 'updates-was-absent') | Out-Null
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $provision 'ensure-runtime.ps1') -Deferred
    if ($LASTEXITCODE -ne 0 -or (Test-Path -LiteralPath $settings)) { throw 'Default preferences not restored' }
    Write-Host 'Legacy rollback, detached prerequisite request, paused polling and restoration verified without modifying the system runtime.'
} finally {
    Start-Sleep -Milliseconds 500
    if (Test-Path -LiteralPath $sentinel) { Copy-Item -LiteralPath $sentinel -Destination $settings -Force } else { Remove-Item -LiteralPath $settings -Force -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath $app,$work -Recurse -Force -ErrorAction SilentlyContinue
}
