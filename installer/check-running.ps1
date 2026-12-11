$ErrorActionPreference = 'Stop'
try {
    if (Get-Process -Name BackupDesk,RodajeBackup,BackupDesk-core -ErrorAction SilentlyContinue) { exit 10 }
    exit 0
} catch { exit 1 }
