# Backup Desk 1.4.1 — Installer lifecycle and update trial

Apply to the source repository after the 1.4.0 installer extraction fix. This patch changes the release version, installer and Windows CI, not backup data or the transfer engine. No local rebuild or reinstall on the first PC: keep its installed 1.4.0 to exercise the actual updater.

1. Extract this ZIP into `C:\Projects\BackupDesk` (direct project root). Run `.\.venv\Scripts\python.exe -m pytest -q`.
2. Review `git diff --stat` and `git status --short`, stage, commit and push main. Confirm the Windows CI job passes, including silent installation, reinstallation and uninstallation.
3. Create and push annotated tag `v1.4.1` after CI passes. The workflow creates a draft. Do not overwrite or reuse the `v1.4.0` tag.
4. Review the exact release artifacts, checksums and distribution license/source checklist. The updater only supports public stable GitHub releases. Do not publish binaries until their redistribution obligations are resolved. It is not necessary to publish the 1.4.0 draft first.
5. After the new release is public and stable, configure the installed 1.4.0 via its tray menu (Configurar actualizaciones) with the public `owner/backup-desk` repository on your own PC; do not commit personal settings. The updater checks the new release, waits until the current file finishes, verifies the package and replaces local binaries. Inspect `%LOCALAPPDATA%\BackupDesk\update.log`. A ZIP-only installation may not register an uninstaller; installing via graphical setup is necessary for that registration.
6. On the second PC, use the new graphical setup, test Finish with launch checked/unchecked, and attach the existing NAS backup in observer mode. Test the SMB locks separately before moving the disk. Preserve the only original copy.

This patch deliberately defers scan scheduling, historical speed/ETA and folder-tree/inventory improvements to the next version, keeping the backup engine unchanged for the first two-PC trial. The installer asks the user to close normally; it does not kill a running backup. Silent operation must fail if an app is open. The uninstaller preserves local configuration and previous binaries, never reads or deletes NAS files.

Windows/NSIS compilation and behavioral tests are pending in GitHub Actions. Static checks do not substitute for a real installer test. The executable remains unsigned.
