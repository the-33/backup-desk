param([switch]$SkipTests,[string]$ReleaseRepository = $env:GITHUB_REPOSITORY)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Run-Checked { param([scriptblock]$Command) & $Command; if ($LASTEXITCODE -ne 0) { throw "Comando fallido: $LASTEXITCODE" } }
$venv = Join-Path $PSScriptRoot '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $python)) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -c "import sys; assert sys.version_info >= (3, 10) and sys.maxsize > 2**32"
        if ($LASTEXITCODE -ne 0) { throw 'Instala Python 3.12 o 3.13 de 64 bits desde python.org.' }
        Run-Checked { py -3 -m venv $venv }
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        Run-Checked { python -c "import sys; assert sys.version_info >= (3, 10) and sys.maxsize > 2**32" }
        Run-Checked { python -m venv $venv }
    } else { throw 'Instala Python 3.12 o 3.13 de 64 bits desde https://www.python.org/downloads/windows/ y vuelve a ejecutar.' }
}
Run-Checked { & $python -m pip install -r requirements-build.txt }
if (-not $SkipTests) { Run-Checked { & $python -m pytest -q } }
Run-Checked { & $python -m PyInstaller --noconfirm --clean --windowed --onedir --name BackupDesk launch.py }
$built = Join-Path $PSScriptRoot 'dist\BackupDesk\BackupDesk.exe'
if (-not (Test-Path $built)) { throw 'No se ha generado el ejecutable.' }
Write-Host "Aplicacion generada: $built" -ForegroundColor Green
Write-Host 'Puedes copiar la carpeta dist\BackupDesk completa a otro ordenador sin instalar Python en el.'

$version = (& $python -c "from backup_desk import __version__; print(__version__)").Trim()
if ($LASTEXITCODE -ne 0) { throw 'No se pudo leer la version' }
Set-Content -LiteralPath (Join-Path $PSScriptRoot 'dist\BackupDesk\VERSION') -Value $version -Encoding ascii
if ($ReleaseRepository) {
    if ($ReleaseRepository -notmatch '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$') { throw 'Repositorio invalido' }
    Set-Content -LiteralPath (Join-Path $PSScriptRoot 'dist\BackupDesk\release-repository.txt') -Value $ReleaseRepository -Encoding ascii
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'install-release.ps1') -Destination (Join-Path $PSScriptRoot 'dist\BackupDesk\install-release.ps1')

# Collect exact build provenance and original license notices alongside the binary.
$commit = $env:GITHUB_SHA
if (-not $commit) { $commit = '' }
if (-not $ReleaseRepository) { $ReleaseRepository = '' }
Run-Checked { & $python tools/release_notices.py dist/BackupDesk "--repo=$ReleaseRepository" "--commit=$commit" }
