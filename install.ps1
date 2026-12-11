param([switch]$NoStartup,[switch]$Rebuild,[string]$ReleaseRepository)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$built = Join-Path $PSScriptRoot 'dist\BackupDesk'
if ($Rebuild -or -not (Test-Path (Join-Path $built 'BackupDesk.exe'))) {
    & (Join-Path $PSScriptRoot 'build.ps1') -ReleaseRepository $ReleaseRepository
}
& (Join-Path $built 'install-release.ps1') -NoStartup:$NoStartup
