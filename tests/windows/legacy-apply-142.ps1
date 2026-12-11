param([int]$ParentPid,[string]$Root,[string]$Work)
$ErrorActionPreference='Stop'
$dest=Join-Path $Root 'App'
$stage=Join-Path $Work 'App'
$previous=Join-Path $Root ('App-previous-'+[guid]::NewGuid().ToString('N'))
$log=Join-Path $Root 'update.log'
function Log($s) { Add-Content -LiteralPath $log -Value "$(Get-Date -Format o) $s" }
try {
    $parent=Get-Process -Id $ParentPid -ErrorAction SilentlyContinue
    if ($parent -and -not $parent.WaitForExit(120000)) { throw 'La aplicacion no ha terminado' }
    if (Get-Process -Name BackupDesk,RodajeBackup -ErrorAction SilentlyContinue) { throw 'Otra instancia sigue abierta' }
    Move-Item -LiteralPath $dest -Destination $previous
    try {
        Move-Item -LiteralPath $stage -Destination $dest
        $p=Start-Process -FilePath (Join-Path $dest 'BackupDesk.exe') -WorkingDirectory $dest -ArgumentList '--tray' -PassThru
        if ($p.WaitForExit(5000)) { throw "Inicio fallido: $($p.ExitCode)" }
        # A standalone installer may have registered an uninstaller outside App.
        # Do not create a broken uninstall entry on older ZIP-only installations.
        try {
            $key='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\BackupDesk'
            if ((Test-Path $key) -and (Test-Path (Join-Path $Root 'Uninstall.exe'))) {
                $v=(Get-Content -LiteralPath (Join-Path $dest 'VERSION') -Raw).Trim()
                Set-ItemProperty -LiteralPath $key -Name DisplayVersion -Value $v
            }
        } catch { Log "No se pudo actualizar el registro de desinstalacion: $_" }
        Log 'Actualizacion instalada; version anterior conservada'
    } catch {
        if (Get-Process -Name BackupDesk,RodajeBackup -ErrorAction SilentlyContinue) { throw }
        if (Test-Path $dest) { Move-Item -LiteralPath $dest -Destination (Join-Path $Work 'failed-App') }
        Move-Item -LiteralPath $previous -Destination $dest
        Start-Process -FilePath (Join-Path $dest 'BackupDesk.exe') -WorkingDirectory $dest -ArgumentList '--tray'
        throw
    }
} catch { Log "ERROR: $_" }
