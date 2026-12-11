param([switch]$Silent)
$ErrorActionPreference = 'Stop'
$log = Join-Path $env:TEMP 'BackupDesk-setup.log'
try {
    if (Get-Process -Name BackupDesk,RodajeBackup -ErrorAction SilentlyContinue) { throw 'Close Backup Desk from the tray before installing.' }
    $payload = Join-Path $PSScriptRoot 'payload'
    Expand-Archive -LiteralPath (Join-Path $PSScriptRoot 'BackupDesk-windows-x64.zip') -DestinationPath $payload
    & (Join-Path $payload 'install-release.ps1') -NoLaunch:$Silent
    'Installation completed successfully.' | Set-Content -LiteralPath $log
    exit 0
} catch {
    $_ | Out-String | Set-Content -LiteralPath $log
    exit 1
}
