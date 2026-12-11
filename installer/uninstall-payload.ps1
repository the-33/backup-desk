$ErrorActionPreference = 'Stop'
$log = Join-Path $env:TEMP 'BackupDesk-uninstall.log'
try {
    if (Get-Process -Name BackupDesk,RodajeBackup,BackupDesk-core -ErrorAction SilentlyContinue) { exit 10 }
    $root = Join-Path $env:LOCALAPPDATA 'BackupDesk'
    $app = Join-Path $root 'App'
    # Never follow a redirected installation root or app directory.
    foreach ($path in @($root,$app)) {
        if (Test-Path -LiteralPath $path) {
            if ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw 'No se desinstala una ruta redirigida.'
            }
        }
    }
    if (Test-Path -LiteralPath $app) {
        # Reject nested junctions/symlinks before recursive removal.
        $pending = New-Object 'System.Collections.Generic.Stack[string]'
        $pending.Push($app)
        while ($pending.Count -gt 0) {
            foreach ($item in Get-ChildItem -LiteralPath ($pending.Pop()) -Force) {
                if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Hay una ruta redirigida en App.' }
                if ($item.PSIsContainer) { $pending.Push($item.FullName) }
            }
        }
        Remove-Item -LiteralPath $app -Recurse -Force
    }
    $run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
    Remove-ItemProperty -LiteralPath $run -Name 'BackupDesk' -ErrorAction SilentlyContinue
    $shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'Backup Desk.lnk'
    if (Test-Path -LiteralPath $shortcut) { Remove-Item -LiteralPath $shortcut -Force }
    'Desinstalacion completada. Se conservan perfiles, preferencias y datos.' | Set-Content -LiteralPath $log
    exit 0
} catch {
    $_ | Out-String | Set-Content -LiteralPath $log
    exit 1
}
