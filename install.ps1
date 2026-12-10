param([switch]$NoStartup)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$built = Join-Path $PSScriptRoot 'dist\RodajeBackup'
if (-not (Test-Path (Join-Path $built 'RodajeBackup.exe'))) {
    & (Join-Path $PSScriptRoot 'build.ps1')
}
if (Get-Process RodajeBackup -ErrorAction SilentlyContinue) { throw 'Cierra Rodaje Backup desde el menu de la bandeja antes de instalar.' }
$root = Join-Path $env:LOCALAPPDATA 'RodajeBackup'
$dest = Join-Path $root 'App'
$stage = Join-Path $root ('App-install-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force $root | Out-Null
Copy-Item -LiteralPath $built -Destination $stage -Recurse
if (-not (Test-Path (Join-Path $stage 'RodajeBackup.exe'))) { throw 'Copia de instalacion incompleta.' }
# Keep old installation rather than deleting user data or overwriting a running binary.
if (Test-Path $dest) { Move-Item -LiteralPath $dest -Destination (Join-Path $root ('App-previous-' + [guid]::NewGuid().ToString('N'))) }
Move-Item -LiteralPath $stage -Destination $dest
$exe = Join-Path $dest 'RodajeBackup.exe'
$shell = New-Object -ComObject WScript.Shell
$menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Rodaje Backup.lnk'
$shortcut = $shell.CreateShortcut($menu)
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $dest
$shortcut.Save()
$run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
if (-not $NoStartup) { New-Item -Path $run -Force | Out-Null; New-ItemProperty -Path $run -Name 'RodajeBackup' -Value ('"' + $exe + '" --tray') -PropertyType String -Force | Out-Null }
Start-Process -FilePath $exe -WorkingDirectory $dest
Write-Host 'Rodaje Backup instalado en el perfil de Windows. No requiere permisos de administrador.' -ForegroundColor Green
