# Isolated test of Windows exclusive file sharing on the real SMB server.
# No Backup Desk profile, file, manifest, or checkpoint is accessed.
param(
    [Parameter(Mandatory=$true)][ValidateSet('Hold','Probe')][string]$Mode,
    [Parameter(Mandatory=$true)][string]$Share,
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-zA-Z0-9-]{8,40}$')][string]$ProbeId,
    [ValidateRange(10,300)][int]$Seconds=90
)
$ErrorActionPreference='Stop'
if ($Share -notmatch '^\\\\[^\\]+\\[^\\]+\\?$') { throw 'Usa la raiz de un recurso SMB UNC (no una carpeta de respaldo).' }
$folder=Join-Path $Share ('.backup-desk-smb-probe-'+$ProbeId)
$lock=Join-Path $folder 'probe.lock'
if ($Mode -eq 'Hold') {
    if (Test-Path -LiteralPath $folder) { throw 'Ya existe este identificador de prueba; usa uno nuevo.' }
    New-Item -ItemType Directory -Path $folder | Out-Null
    $stream=[IO.File]::Open($lock,[IO.FileMode]::CreateNew,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
    try {
        Write-Host "BLOQUEO ADQUIRIDO: $lock"; Write-Host "Prueba el otro equipo durante $Seconds segundos."
        Start-Sleep -Seconds $Seconds
    } finally { $stream.Dispose() }
    Write-Host 'BLOQUEO LIBERADO. Repite Probe en el otro equipo.'
} else {
    if (-not (Test-Path -LiteralPath $folder -PathType Container)) { throw 'No existe la carpeta aislada de prueba.' }
    try {
        $stream=[IO.File]::Open($lock,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::None)
        $stream.Dispose(); Write-Host 'LIBRE: se ha podido abrir el bloqueo exclusivamente.'
    } catch [IO.IOException] {
        $code=$_.Exception.HResult -band 0xffff
        if ($code -in @(32,33)) { Write-Host "OCUPADO: SMB impide la apertura incompatible (Win32 $code)." }
        else { throw }
    }
}
