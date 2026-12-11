param([switch]$Silent)
$ErrorActionPreference = 'Stop'
$log = Join-Path $env:TEMP 'BackupDesk-setup.log'
try {
    if (Get-Process -Name BackupDesk,RodajeBackup -ErrorAction SilentlyContinue) { throw 'Close Backup Desk from the tray before installing.' }
    # Use the .NET Framework API available in Windows PowerShell 5.1.
    # The NSIS payload is a trusted embedded archive, extracted into a fresh
    # directory inside the private plugin directory (never over an installation).
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = Join-Path $PSScriptRoot 'BackupDesk-windows-x64.zip'
    $payload = Join-Path $PSScriptRoot ('payload-' + [guid]::NewGuid().ToString('N'))
    [System.IO.Compression.ZipFile]::ExtractToDirectory($archive, $payload)
    if (-not (Test-Path -LiteralPath (Join-Path $payload 'install-release.ps1') -PathType Leaf)) {
        throw 'Incomplete embedded release archive.'
    }
    & (Join-Path $payload 'install-release.ps1') -NoLaunch:$Silent
    'Installation completed successfully.' | Set-Content -LiteralPath $log
    exit 0
} catch {
    $_ | Out-String | Set-Content -LiteralPath $log
    exit 1
}
