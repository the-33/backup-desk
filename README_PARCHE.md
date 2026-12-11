# Backup Desk 1.4.0 — Migration from 1.3.4

This source ZIP is not a precompiled release. Close the running application from the tray first. Do not delete or rename NAS metadata. Do not run versions 1.3.x on a new 1.4+ backup.

From the existing source checkout, extract over the root. The previous `rodaje_backup` source directory is not removed by ZIP extraction. Move that directory outside the checkout (or remove it using Git after verifying the working tree); the new package is `backup_desk`. Do not delete your local application data. Then run `install.ps1 -Rebuild`. If you rename the checkout, recreate the Python virtual environment because venv launchers embed absolute paths. The old compiled app in `%LOCALAPPDATA%\RodajeBackup` is intentionally retained as a recovery copy; the new installer disables its startup entry and the new application copies local state automatically under both local application locks. Do not use the old executable or pinned shortcut after migrating.

The legacy `.rodaje-backup` directory of any existing NAS project remains in place. New projects use `.backup-desk`. There is no bulk NAS migration, and no movement of existing final files, partials, checkpoints or conflicts. The new app reuses the same project identity and lock. If both metadata directories are present, stop and investigate; do not delete one arbitrarily.

Validate the existing profile, source identity, verified file count, current partial and startup entry before publishing. The new update settings preserve the existing preferences; configure the public repository once it exists. Older updaters cannot install the renamed release automatically; manually install this version first.

Public repository: audit the full Git history, not just HEAD, before pushing. Earlier documentation may contain private example paths. Keep a private local history branch and publish a clean snapshot if needed. This patch does not change or publish the local Git history. Do not commit this patch note, settings, media, credentials, binaries or NAS metadata.

Validation: 105 non-Qt tests passed in the preparation environment; Qt tests and Windows installer execution must be validated on Windows. The source package does not contain a Windows executable. See README.md for release and cross-client testing.
