# Backup Desk 1.4.2 — Continuous queue and remote activity

Apply to the 1.4.1 source checkout. Extract this ZIP directly into the repository root. Do not reinstall the first PC: keep its installed 1.4.0 to exercise the real automatic updater. Keep the second PC on 1.4.1 to test the graphical upgrade with the application running.

## Build and validate

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive -Path "$HOME\Downloads\OperaGX\BackupDesk-1.4.2.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git status --short
git diff --stat
```

Review changes before staging. Commit/push, wait for the Windows workflow (including running-installer refusal, TLS, install/reinstall/uninstall). Create the annotated tag `v1.4.2` only after CI passes. The tagged workflow creates a draft; verify both package checksums and the exact binary inventory and source/notice obligations before public distribution. Do not publish v1.4.0 or v1.4.1 drafts just to test upgrades. A 1.4.0 client can update directly to 1.4.2. The ZIP/EXE are unsigned. Public repository visibility also exposes eligible Actions artifacts; review old artifacts and history before the switch.

## Runtime validation

- On the second PC, start 1.4.2 setup with 1.4.1 running. It should request normal tray exit (Retry/Cancel). Cancel should leave the old application intact. Start again, close normally, Retry, complete installation, and verify 1.4.2.
- Attach the existing NAS profile and original volume. Keep the other PC as a monitor. Compare scan count, scan duration (`backup.log`), time to first transfer, and gaps between small files. Check several completed files' independent SHA-256 values. A scan can still be slow initially; it must not repeat after every small file.
- The first PC remains on 1.4.0 until the reviewed 1.4.2 stable release is public. Then use the existing automatic update menu. Verify version and `%LOCALAPPDATA%\BackupDesk\update.log`; confirm the configuration and profile persist. An installation originally made from ZIP may still need the graphical setup to register the uninstaller.
- Repeat on both 1.4.2 clients with a synthetic isolated test profile before deliberate simultaneous writer or disconnect tests. Confirm remote scanning/verification is reported, remote lock release is observed, checkpoint continuation and final digest are correct. Do not force-unlock or delete partials; do not move a drive while it is in use.

## Scope and limitations

This version focuses on the engine, discovery, telemetry and packaging. It retains the existing shared metadata namespace, manifests, checkpoint format, lock and non-overwriting publication. It adds `activity.json` as best-effort compact telemetry only. Older 1.4.x clients ignore it and still read `status.json`. Full NAS reconciliation is still periodic and may be slow over high-latency SMB; it is no longer forced after each 15-second processing window. Local discovery uses metadata; a complete SHA-256 audit is still necessary to detect changes with identical metadata. Windows device events, real SMB performance, graphical installer/automatic updates, and exact new binary licensing have to be validated on Windows. The next iteration will cover the remaining historical speed/ETA and full folder tree/inventory UI changes.
