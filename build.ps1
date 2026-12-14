param([switch]$SkipTests,[string]$ReleaseRepository = $env:GITHUB_REPOSITORY,[string]$PythonExecutable)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
# Legacy csc.exe expects a native Windows path, not installer/RuntimeLauncher.cs.
$launcherSource = Join-Path $PSScriptRoot 'installer\RuntimeLauncher.cs'
if (-not (Test-Path -LiteralPath $launcherSource -PathType Leaf)) { throw "Missing runtime launcher source: $launcherSource" }
$launcherSource = (Resolve-Path -LiteralPath $launcherSource).ProviderPath
function Run-Checked { param([scriptblock]$Command) & $Command; if ($LASTEXITCODE -ne 0) { throw "Comando fallido: $LASTEXITCODE" } }
$venv = Join-Path $PSScriptRoot '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
if ($PythonExecutable) {
    Run-Checked { & $PythonExecutable -c "import sys; assert sys.version_info[:2] == (3,12) and sys.maxsize > 2**32" }
    if (-not (Test-Path $python)) { Run-Checked { & $PythonExecutable -m venv $venv } }
    Run-Checked { & $python -c "import sys; assert sys.version_info[:2] == (3,12) and sys.maxsize > 2**32" }
}
if (-not (Test-Path $python)) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3.12 -c "import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32"
        if ($LASTEXITCODE -ne 0) { throw 'Instala Python 3.12 de 64 bits desde python.org.' }
        Run-Checked { py -3.12 -m venv $venv }
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        Run-Checked { python -c "import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32" }
        Run-Checked { python -m venv $venv }
    } else { throw 'Instala Python 3.12 de 64 bits desde https://www.python.org/downloads/windows/ y vuelve a ejecutar.' }
}
Run-Checked { & $python -c "import sys; assert sys.version_info[:2] == (3,12) and sys.maxsize > 2**32" }
Run-Checked { & $python -m pip install -r requirements-build.txt }
if (-not $SkipTests) { Run-Checked { & $python -m pytest -q } }
$version = (& $python -c "from backup_desk import __version__; print(__version__)").Trim()
if ($LASTEXITCODE -ne 0) { throw 'No se pudo leer la version' }
$resourceDir = Join-Path $PSScriptRoot 'build'
Run-Checked { & $python tools/write_version_resources.py $resourceDir $version }
$versionResource = Join-Path $resourceDir 'backupdesk-version-info.txt'
$assemblyResource = Join-Path $resourceDir 'BackupDeskAssemblyInfo.cs'
Run-Checked { & $python -m PyInstaller --noconfirm --clean --windowed --onedir --name BackupDesk --version-file $versionResource launch.py }
$built = Join-Path $PSScriptRoot 'dist\BackupDesk\BackupDesk.exe'
if (-not (Test-Path $built)) { throw 'No se ha generado el ejecutable.' }
Run-Checked { & $python tools/prune_distribution.py dist/BackupDesk }
# The legacy updater always starts BackupDesk.exe. Build a CLR-only launcher
# which can prepare the VC prerequisite even before the frozen Python can load.
$launcherIcon = Join-Path $resourceDir 'BackupDesk.ico'
Run-Checked { & $python tools/copy_exe_icon.py $built $launcherIcon }
$coreExe = Join-Path $PSScriptRoot 'dist/BackupDesk/BackupDesk-core.exe'
Move-Item -LiteralPath $built -Destination $coreExe
$csc = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (-not (Test-Path -LiteralPath $csc -PathType Leaf)) { throw 'Windows .NET Framework C# compiler not found' }
Write-Host "Compiling runtime launcher: $launcherSource"
Run-Checked { & $csc /nologo /target:winexe /platform:x64 /optimize+ /reference:System.Web.Extensions.dll "/win32icon:$launcherIcon" "/out:$built" $launcherSource $assemblyResource }
if (-not (Test-Path -LiteralPath $built -PathType Leaf)) { throw 'Runtime launcher executable was not generated' }
Run-Checked { & $python tools/copy_exe_icon.py --verify $coreExe $built }
Copy-Item -LiteralPath 'installer/ensure-runtime.ps1' -Destination 'dist/BackupDesk/ensure-runtime.ps1'

# Compare retained Qt binaries to the two exact, hash-pinned public wheels.
$wheelAudit = Join-Path ([IO.Path]::GetTempPath()) ('BackupDesk-wheels-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $wheelAudit | Out-Null
try {
    Run-Checked { & $python -m pip download --index-url https://pypi.org/simple --only-binary=:all: --no-deps --dest $wheelAudit PySide6-Essentials==6.12.1 shiboken6==6.12.1 }
    Run-Checked { & $python tools/audit_distribution.py dist/BackupDesk $wheelAudit }
} finally { Remove-Item -LiteralPath $wheelAudit -Recurse -Force }
Run-Checked { & (Join-Path $PSScriptRoot 'dist/BackupDesk/check-runtime.ps1') }
Write-Host "Aplicacion generada: $built" -ForegroundColor Green
Write-Host 'Puedes copiar la carpeta dist\BackupDesk completa a otro ordenador sin instalar Python en el.'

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
$noticeArgs = @('tools/release_notices.py','dist/BackupDesk',"--repo=$ReleaseRepository","--commit=$commit")
if ($env:GITHUB_ACTIONS -eq 'true') { $noticeArgs += '--upstream-notices' }
Run-Checked { & $python @noticeArgs }
Run-Checked { & $python tools/smoke_distribution.py $built }
