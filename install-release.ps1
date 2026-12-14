param([switch]$NoStartup,[switch]$NoLaunch)
$ErrorActionPreference = 'Stop'
if (Get-Process -Name BackupDesk,RodajeBackup,BackupDesk-core -ErrorAction SilentlyContinue) { throw 'Close Backup Desk from the tray before installing.' }
& (Join-Path $PSScriptRoot 'ensure-runtime.ps1')
if ($LASTEXITCODE -ne 0) { throw 'Microsoft Visual C++ prerequisite failed; existing installation unchanged. See runtime-install.log.' }
$root = Join-Path $env:LOCALAPPDATA 'BackupDesk'
$legacyRoot = Join-Path $env:LOCALAPPDATA 'RodajeBackup'
$dest = Join-Path $root 'App'
$stage = Join-Path $root ('App-install-' + [guid]::NewGuid().ToString('N'))
$old = Join-Path $root ('App-previous-' + [guid]::NewGuid().ToString('N'))
$run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$runValues = Get-ItemProperty -LiteralPath $run -ErrorAction SilentlyContinue
$existing = (Test-Path $dest) -or (Test-Path (Join-Path $legacyRoot 'settings.json')) -or (Test-Path (Join-Path $legacyRoot 'App'))
$startup = -not $NoStartup -and ((-not $existing) -or [bool]$runValues.BackupDesk -or [bool]$runValues.RodajeBackup)
New-Item -ItemType Directory -Force $root | Out-Null
if ((Resolve-Path $PSScriptRoot).Path -eq $dest) { throw 'Run this installer from the extracted release, not App.' }
Copy-Item -LiteralPath $PSScriptRoot -Destination $stage -Recurse
if (-not (Test-Path (Join-Path $stage 'BackupDesk.exe') -PathType Leaf) -or -not (Test-Path (Join-Path $stage '_internal') -PathType Container)) { throw 'Incomplete installation.' }
if (Test-Path $dest) { Move-Item -LiteralPath $dest -Destination $old }
try { Move-Item -LiteralPath $stage -Destination $dest } catch { if (Test-Path $old) { Move-Item -LiteralPath $old -Destination $dest }; throw }
$exe = Join-Path $dest 'BackupDesk.exe'
$shell = New-Object -ComObject WScript.Shell
$programs = [Environment]::GetFolderPath('Programs')
$menu = Join-Path $programs 'Backup Desk.lnk'
$legacyMenu = Join-Path $programs 'Rodaje Backup.lnk'
$shortcut = $shell.CreateShortcut($menu)
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $dest
$shortcut.IconLocation = ((Join-Path $dest 'BackupDesk-core.exe') + ",0")
$shortcut.Save()
if (Test-Path -LiteralPath $legacyMenu) {
    try {
        $legacy = $shell.CreateShortcut($legacyMenu)
        if ($legacy.TargetPath -eq (Join-Path $legacyRoot 'App\RodajeBackup.exe')) { Remove-Item -LiteralPath $legacyMenu -ErrorAction Stop }
    } catch { Write-Warning 'Could not remove the legacy shortcut.' }
}
New-Item -Path $run -Force | Out-Null
if ($startup) { New-ItemProperty -Path $run -Name 'BackupDesk' -Value ('"' + $exe + '" --tray') -PropertyType String -Force | Out-Null }
else { Remove-ItemProperty -Path $run -Name 'BackupDesk' -ErrorAction SilentlyContinue }
Remove-ItemProperty -Path $run -Name 'RodajeBackup' -ErrorAction SilentlyContinue
if (-not $NoLaunch) { Start-Process -FilePath $exe -WorkingDirectory $dest }
Write-Host 'Backup Desk installed. No Python or administrator privileges required.' -ForegroundColor Green
