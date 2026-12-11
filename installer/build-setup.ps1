param([Parameter(Mandatory=$true)][string]$Version,[switch]$PrepareOnly)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$nsis = Join-Path ${env:ProgramFiles(x86)} 'NSIS\makensis.exe'
if (-not (Test-Path $nsis)) { throw 'NSIS is required (install the NSIS package via Chocolatey).' }
$nsisRoot = Split-Path $nsis
$nsisVersion = (& $nsis /VERSION | Out-String).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Unable to identify NSIS' }
$noticeDir = 'dist/BackupDesk/licenses/NSIS'
if ($PrepareOnly) {
    New-Item -ItemType Directory -Force $noticeDir | Out-Null
    $notices = @(Get-ChildItem -LiteralPath $nsisRoot -File | Where-Object { $_.Name -match '^(copying|license|licence)' })
    if ($notices.Count -eq 0) { throw 'NSIS distribution license missing' }
    $notices | Copy-Item -Destination $noticeDir
    "NSIS compiler: $nsisVersion`nSource and license: https://nsis.sourceforge.io/License`nhttps://sourceforge.net/projects/nsis/files/NSIS%203/`nSetup uses zlib compression." | Set-Content -Encoding utf8 (Join-Path $noticeDir 'SOURCE.txt')
    $manifestPath = 'dist/BackupDesk/BUILD-DEPENDENCIES.json'
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $metadata = [ordered]@{ version = $nsisVersion; compression = 'zlib'; license_files = @($notices | ForEach-Object { 'licenses/NSIS/' + $_.Name }); source = 'https://sourceforge.net/projects/nsis/files/NSIS%203/' }
    $manifest | Add-Member -NotePropertyName standalone_installer -NotePropertyValue $metadata -Force
    $manifest | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $manifestPath -Encoding utf8
    Add-Content -LiteralPath 'dist/BackupDesk/SOURCE.md' -Value "`nStandalone installer: NSIS $nsisVersion (zlib compression); see licenses/NSIS/SOURCE.txt and installer/ in the application source."
    return
}
Push-Location $PSScriptRoot
try {
    & $nsis "/DAPP_VERSION=$Version" setup.nsi
    if ($LASTEXITCODE -ne 0) { throw 'NSIS compilation failed' }
} finally { Pop-Location }
