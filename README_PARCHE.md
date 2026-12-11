# Backup Desk 1.4.0 — Installer and distribution refinement

Apply on top of 1.4.0 + the GPL publication patch. The version and backup engine are unchanged. Existing installed backups may continue while source files are updated and CI builds. Close the running application before installing any new binary.

```powershell
Set-Location C:\Projects\BackupDesk
$zip = "$HOME\Downloads\OperaGX\BackupDesk-1.4.0-installer.zip"
Expand-Archive -Path $zip -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git add -A
git diff --cached --stat
git commit -m "build: add standalone Windows installer and refine distribution"
git push origin main
gh run watch --exit-status
```

The local environment can retain older installed Qt Addons; the clean CI environment installs only pinned Essentials. CI validates Python 3.12 x64, removes unneeded Qt binaries only after checking PE imports, collects upstream notices, checks the frozen GUI, compiles the NSIS installer and silently installs/tests it. The installer wraps the exact ZIP and calls the existing installation script. No Python or administrator privileges needed. It has no automatic uninstaller yet. The binary and setup are unsigned.

After the new main CI run succeeds, and **only if v1.4.0 is still a private unpublished draft**, replace the draft/tag:

```powershell
gh release view v1.4.0 --json isDraft,tagName
# Confirm isDraft=true before continuing.
gh release delete v1.4.0 --yes
if ($LASTEXITCODE -ne 0) { throw 'Draft deletion failed' }
git push origin --delete v1.4.0
if ($LASTEXITCODE -ne 0) { throw 'Remote tag deletion failed' }
git tag -d v1.4.0
git tag -a v1.4.0 -m "Backup Desk 1.4.0 - First public release"
git push origin v1.4.0
```

Wait for the new CI result and review the regenerated draft's six assets. Download to a **new directory**, verify both SHA-256 files, inspect bundled notices and corresponding source, and test the installer on a separate machine. Do not publish before reviewing binary redistribution permissions and source availability. Source URLs/notice collection are not legal certification.
