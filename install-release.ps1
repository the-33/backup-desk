param([switch]$NoStartup)
$ErrorActionPreference = 'Stop'
if (Get-Process RodajeBackup -ErrorAction SilentlyContinue) { throw 'Cierra Backup Desk desde el menu de la bandeja antes de instalar.' }
$root = Join-Path $env:LOCALAPPDATA 'RodajeBackup'
$dest = Join-Path $root 'App'
$stage = Join-Path $root ('App-install-' + [guid]::NewGuid().ToString('N'))
$old = Join-Path $root ('App-previous-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force $root | Out-Null
if ((Resolve-Path $PSScriptRoot).Path -eq $dest) { throw 'Ejecuta el instalador desde la carpeta descomprimida, no desde App.' }
Copy-Item -LiteralPath $PSScriptRoot -Destination $stage -Recurse
if (-not (Test-Path (Join-Path $stage 'RodajeBackup.exe'))) { throw 'Copia de instalacion incompleta.' }
if (Test-Path $dest) { Move-Item -LiteralPath $dest -Destination $old }
try { Move-Item -LiteralPath $stage -Destination $dest } catch { if (Test-Path $old) { Move-Item -LiteralPath $old -Destination $dest }; throw }
$exe = Join-Path $dest 'RodajeBackup.exe'
$shell = New-Object -ComObject WScript.Shell
$programs = [Environment]::GetFolderPath('Programs')
$menu = Join-Path $programs 'Backup Desk.lnk'
$legacyMenu = Join-Path $programs 'Rodaje Backup.lnk'
$shortcut = $shell.CreateShortcut($menu)
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $dest
$shortcut.Save()
# Remove only the previous installer shortcut when it points to this installation.
if (Test-Path -LiteralPath $legacyMenu) {
    try {
        $legacy = $shell.CreateShortcut($legacyMenu)
        if ($legacy.TargetPath -eq $exe) { Remove-Item -LiteralPath $legacyMenu -ErrorAction Stop }
    } catch { Write-Warning 'No se pudo retirar el acceso directo antiguo.' }
}
$run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
if (-not $NoStartup) { New-Item -Path $run -Force | Out-Null; New-ItemProperty -Path $run -Name 'RodajeBackup' -Value ('"' + $exe + '" --tray') -PropertyType String -Force | Out-Null }
Start-Process -FilePath $exe -WorkingDirectory $dest
Write-Host 'Backup Desk instalado. No requiere Python ni permisos de administrador.' -ForegroundColor Green
