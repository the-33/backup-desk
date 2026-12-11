param([switch]$Silent)
$ErrorActionPreference = 'Stop'
$log = Join-Path $env:TEMP 'BackupDesk-setup.log'
$code = 20
try {
    if (Get-Process -Name BackupDesk,RodajeBackup,BackupDesk-core -ErrorAction SilentlyContinue) {
        $code = 10
        throw 'Cierra Backup Desk desde la bandeja del sistema antes de instalar.'
    }
    # The embedded archive is extracted into a fresh private directory.
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = Join-Path $PSScriptRoot 'BackupDesk-windows-x64.zip'
    $payload = Join-Path $PSScriptRoot ('payload-' + [guid]::NewGuid().ToString('N'))
    [System.IO.Compression.ZipFile]::ExtractToDirectory($archive, $payload)
    if (-not (Test-Path -LiteralPath (Join-Path $payload 'install-release.ps1') -PathType Leaf)) {
        throw 'El paquete de instalacion esta incompleto.'
    }
    $code = 30
    # The wizard alone owns the optional launch on its Finish page.
    & (Join-Path $payload 'install-release.ps1') -NoLaunch
    'Instalacion completada correctamente.' | Set-Content -LiteralPath $log
    exit 0
} catch {
    $_ | Out-String | Set-Content -LiteralPath $log
    exit $code
}
