# Provision the Windows runtime from Microsoft, never from a bundled redistributable.
param([switch]$Deferred,[switch]$Automatic,[string]$ApplicationRoot='', [string]$ExpectedVersion='')
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'BackupDesk'
$log = Join-Path $root 'runtime-install.log'
$retry = Join-Path $root 'runtime-retry-after.txt'
$mutex = $null; $owned = $false; $temp = $null; $code = 1; $restoreFailed = $false
function Log([string]$Message) {
    Add-Content -LiteralPath $log -Value "$(Get-Date -Format o) $Message" -Encoding UTF8
}
try {
    New-Item -ItemType Directory -Force -Path $root | Out-Null
    $mutex = [System.Threading.Mutex]::new($false, 'Local\BackupDeskRuntimePrerequisite')
    try { $owned = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $owned = $true }
    if (-not $owned) { throw 'Another Backup Desk runtime installation is in progress.' }
    # Check via separate PowerShell so script output cannot contaminate the exit code.
    $ps = Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\powershell.exe'
    function Test-Prerequisite {
        & $ps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'check-runtime.ps1') | Out-Host
        return $LASTEXITCODE
    }
    $status = Test-Prerequisite
    if ($status -eq 0) { $code = 0 }
    elseif ($status -ne 1) { throw 'Unsupported Windows or invalid runtime requirements.' }
    else {
        if (($Deferred -or $Automatic) -and (Test-Path -LiteralPath $retry)) {
            $until = [DateTimeOffset]::Parse((Get-Content -LiteralPath $retry -Raw).Trim(),[Globalization.CultureInfo]::InvariantCulture)
            if ($until -gt [DateTimeOffset]::UtcNow) { throw 'Automatic prerequisite retry temporarily deferred (see runtime-install.log).' }
        }
        # Avoid repeated UAC prompts after cancellation or failure. An explicit setup is never blocked by this timer.
        [DateTimeOffset]::UtcNow.AddHours(24).ToString('o') | Set-Content -LiteralPath $retry -Encoding ascii
        $temp = Join-Path $root ('runtime-download-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $temp | Out-Null
        $exe = Join-Path $temp 'vc_redist.x64.exe'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Log 'Downloading official Microsoft Visual C++ x64 Redistributable.'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://aka.ms/vc14/vc_redist.x64.exe' -OutFile $exe -TimeoutSec 120 -MaximumRedirection 8
        $length = (Get-Item -LiteralPath $exe).Length
        if ($length -lt 100000 -or $length -gt 150MB) { throw 'Unexpected redistributable size.' }
        $signature = Get-AuthenticodeSignature -LiteralPath $exe
        if ($signature.Status -ne 'Valid' -or -not $signature.SignerCertificate -or
            $signature.SignerCertificate.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName,$false) -ne 'Microsoft Corporation') {
            throw 'Microsoft Authenticode signature validation failed.'
        }
        Log 'Microsoft signature verified. Requesting runtime installation; no forced reboot.'
        $p = Start-Process -FilePath $exe -ArgumentList '/install','/passive','/norestart' -Verb RunAs -Wait -PassThru
        Log "Redistributable exit code: $($p.ExitCode)"
        if ($p.ExitCode -in @(3010,1641)) { $code = 3010; throw 'Restart Windows before retrying Backup Desk.' }
        # Even if the installer reports a conflict with an existing newer version, the actual system files decide readiness.
        if ((Test-Prerequisite) -ne 0) { throw "Runtime not ready after installation (exit $($p.ExitCode))." }
        $code = 0
    }
    if ($code -eq 0) {
        Remove-Item -LiteralPath $retry -Force -ErrorAction SilentlyContinue
        Log 'Microsoft Visual C++ x64 runtime ready.'
    }
} catch {
    Log "ERROR: $_"
    Write-Output "Runtime prerequisite: $_"
} finally {
    if ($temp -and (Test-Path -LiteralPath $temp)) { Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue }
    if ($owned) { $mutex.ReleaseMutex() }
    if ($mutex) { $mutex.Dispose() }
}
# A legacy updater rolls back the initial launch. Never replace or move App here.
# If this was a normal launch of an already-installed version, reopen only that exact version.
if ($Deferred -and $code -eq 0) {
    # Restore the previous preference only if it still matches our paused value.
    # A user change during provisioning takes precedence. No original settings file means restore defaults.
    try {
        $settings = Join-Path $root 'updates.json'
        $paused = Join-Path $PSScriptRoot 'updates-paused.json'
        $original = Join-Path $PSScriptRoot 'updates-original.json'
        if ((Test-Path -LiteralPath $paused) -and (Test-Path -LiteralPath $original) -and
            (Test-Path -LiteralPath $settings) -and
            [IO.File]::ReadAllText($settings) -ceq [IO.File]::ReadAllText($paused)) {
            if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'updates-was-absent')) {
                Remove-Item -LiteralPath $settings -Force
            } else {
                # Windows PowerShell 5.1 can coerce $null to an empty string for
                # the .NET string parameter. Use a real same-volume backup path.
                $tmp = Join-Path $root ('updates-restore-' + [guid]::NewGuid().ToString('N') + '.tmp')
                $backup = $tmp + '.bak'
                try {
                    [IO.File]::Copy($original,$tmp)
                    [IO.File]::Replace($tmp,$settings,$backup)
                    Remove-Item -LiteralPath $backup -Force -ErrorAction SilentlyContinue
                } finally {
                    Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
                }
            }
            Log 'Automatic update preference restored. Legacy updater can retry on its next poll.'
        }
    } catch {
        $restoreFailed = $true
        $code = 1
        Log "Failed to restore update preference: $_"
        Write-Output "Failed to restore update preference: $_"
    }
}
if ($Deferred -and $code -eq 0 -and $ApplicationRoot -and $ExpectedVersion) {
    Start-Sleep -Seconds 8
    try {
        $installed = Join-Path $root 'App'
        if ([IO.Path]::GetFullPath($ApplicationRoot) -eq [IO.Path]::GetFullPath($installed) -and
            (Test-Path -LiteralPath (Join-Path $installed 'VERSION')) -and
            (Get-Content -LiteralPath (Join-Path $installed 'VERSION') -Raw).Trim() -eq $ExpectedVersion -and
            -not (Get-Process -Name BackupDesk,BackupDesk-core,RodajeBackup -ErrorAction SilentlyContinue)) {
            Start-Process -FilePath (Join-Path $installed 'BackupDesk.exe') -WorkingDirectory $installed -ArgumentList '--tray'
        }
    } catch { Log "Could not reopen installed version: $_" }
}
if ($Deferred -and $code -ne 0 -and $ApplicationRoot) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $message = 'No se pudo completar el requisito de Microsoft Visual C++ de Backup Desk. La version anterior se conserva si se trata de una actualizacion. Las actualizaciones automaticas pueden estar temporalmente desactivadas para evitar reintentos continuos. Ejecuta el instalador de Backup Desk para reintentar o vuelve a activar las actualizaciones cuando el requisito este resuelto. Consulta runtime-install.log.'
        if ($code -eq 3010) { $message = 'Microsoft Visual C++ requiere reiniciar Windows. Reinicia y vuelve a activar las actualizaciones de Backup Desk o ejecuta el instalador.' }
        [void][Windows.Forms.MessageBox]::Show($message,'Backup Desk',[Windows.Forms.MessageBoxButtons]::OK,[Windows.Forms.MessageBoxIcon]::Warning)
    } catch { Log "Could not display prerequisite status: $_" }
}
if ($Deferred -and -not $restoreFailed) {
    # This directory was created by the launcher outside App; it is not the installed application.
    if ((Split-Path -Parent $PSScriptRoot) -eq $root -and (Split-Path -Leaf $PSScriptRoot) -match '^runtime-bootstrap-[0-9a-f]{32}$') {
        Set-Location -LiteralPath $root
        [Environment]::CurrentDirectory = $root
        Remove-Item -LiteralPath $PSScriptRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
exit $code
