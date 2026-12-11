# Backup Desk 1.4.0 — Installer extraction compatibility fix

This patch replaces `Expand-Archive` in `installer/install-payload.ps1` with the two-argument .NET Framework `ZipFile.ExtractToDirectory` API, using a fresh extraction directory. The Windows PowerShell 5.1 runtime used by NSIS is supported without PowerShell 7. The existing installer process guard, installation script, error propagation, silent-install CI smoke test and updater are unchanged.

Apply over 1.4.0 with the installer and previous CI fix already applied. Commit and push to main; do not rerun the previous failed commit. No local reinstall or interruption of an ongoing backup is needed. After CI passes, regenerate the private draft tag/release as previously planned. Real NSIS and Windows PowerShell 5.1 validation remains in CI.
