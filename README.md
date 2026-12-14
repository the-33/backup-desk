# Backup Desk

**Resumable, integrity-verified file backups for Windows, with explicit lifecycle policies.**

Backup Desk monitors a folder on a local or removable drive, backs up stable files to local, removable or shared filesystem storage, and keeps an inventory so that another Windows computer with access to the same backup can monitor or resume it. No specific network topology, VPN or tunnelling product is required. It is designed for large files and removable media, but is not limited to audiovisual projects.

## Features

- Automatic incremental backups with the original folder structure and a `<folder>_BACKUP` destination.
- Volume identification independent of drive letters, with a physical-device fingerprint when available.
- Stability checks and Windows file-sharing restrictions to avoid copying files still open for writing.
- Resumable transfers with durable SHA-256 checkpoints every 64 MiB, configurable I/O blocks, and selective repair of damaged temporary ranges.
- Full independent SHA-256 read-back before publication. By default, conflicting versions are stored separately and source deletions require a decision. Opt-in policies allow verified replacement or deletion.
- Shared inventory, exclusive filesystem project locks and remote activity monitoring. No shared SQLite database or additional server agent.
- Native Qt Widgets interface, light/dark/system themes, Windows accent, resizable panes, transfer statistics, tray controls and deduplicated completion notifications.
- Per-user Windows installation and automatic updates from stable public GitHub releases, with three-minute background polling and window/tray-aware progress.
- Separate copy/read-back statistics, historical last measured rates, moving-average total ETA and an expandable full-depth folder tree with historical NAS-only records.

The application interface is currently in Spanish. This documentation and the release/build instructions use English.

## License

Backup Desk is free and open-source software licensed under [GNU GPL v3.0 only](LICENSE). Official builds are free of charge. Redistribution, including commercial redistribution, must comply with the GPL. Third-party components keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [distribution review](docs/distribution/LICENSE_COMPLIANCE.md).

## Install on Windows

### From a release (recommended)

**Windows prerequisites:** Windows 10/11 x64, the Windows-provided .NET Framework and a sufficiently recent Microsoft Visual C++ x64 Redistributable. Since 1.4.4, setup and the current updater automatically obtain the signed runtime directly from Microsoft if needed. No manual download or bundled Microsoft DLLs are required. Windows may request administrator approval for the runtime only; Backup Desk itself remains per-user. On a required restart, setup does not force a reboot or replace the existing application. Legacy 1.4.0–1.4.2 updates use the CLR launcher and the previous updater's startup rollback, temporarily pausing update polling while provisioning. A successful prerequisite installation restores the previous update preference; a subsequent automatic poll retries the update. If provisioning fails or is cancelled, the old version is retained when rollback succeeds, and updates may remain paused to prevent a restart/UAC loop; follow the displayed recovery instructions. This transition requires Windows testing. See `RUNTIME-REQUIREMENTS.json` for minimum versions.

Download **`BackupDesk-Setup-windows-x64.exe`** from Releases (not Source code), then open the graphical installer. It contains the same binary payload as the ZIP and installs per user without Python, with administrator approval only if the prerequisite needs installation. The graphical installer detects a running Backup Desk before installation and asks you to exit it normally from the tray; it never terminates an active backup forcibly. The installer uses the same migration-safe installation script as the ZIP. Choose whether to launch Backup Desk on the Finish page. Silent setup (`/S`) installs without launching the application. Since v1.4.1, the graphical setup registers a per-user uninstaller in Windows Settings. Uninstallation removes the installed App, startup entry and Start menu shortcut, but retains local profiles, preferences, logs, migration data, and previous installation copies. It never accesses source drives or NAS backups. A ZIP-only installation or a 1.4.0 installation upgraded automatically may not have an uninstaller registered until the graphical setup has been run. Neither installation nor removal requires deleting backup data on the NAS.

Alternatively, download `BackupDesk-windows-x64.zip` and its `.sha256` file from the project's GitHub Releases page. Extract the complete ZIP, then run in PowerShell from the extracted directory:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-release.ps1
```

You can verify the ZIP independently before extracting it:

```powershell
Get-FileHash .\BackupDesk-windows-x64.zip -Algorithm SHA256
Get-Content .\BackupDesk-windows-x64.zip.sha256
```

Compare the two SHA-256 values (case insensitive). The checksum detects corruption; it is not a digital signature. Only download releases from a repository you trust. The executable is currently unsigned and Windows may display a warning.

The Backup Desk installer requires no Python and requests administrator approval only if the prerequisite needs installation. It installs to `%LOCALAPPDATA%\BackupDesk\App`, creates a Start menu shortcut and enables startup in the tray for a new installation. Use `-NoStartup` to disable startup or change it in the application. An existing installation's startup preference is retained unless `-NoStartup` is specified. The extracted package can also be run portably; automatic updates require the installed `App` location.

### From source

Windows x64, Python 3.12, PowerShell and Git are required for development. Run from the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -Rebuild
```

This creates a virtual environment if needed, installs dependencies, runs tests, builds the PyInstaller onedir package and installs it. For development without installation:

```powershell
.\.venv\Scripts\python.exe -m backup_desk
.\.venv\Scripts\python.exe -m pytest -q
```

### Optional storage diagnostics (1.5.3)

Close the application normally, then set `BACKUPDESK_IO_DIAG=1` in the PowerShell process used to start the application. By default tracing is disabled. Start the installed launcher (or the isolated development instance). Restore or remove the environment variable after starting. Logs are stored only under `%LOCALAPPDATA%\BackupDesk\io-diagnostics`, with four rolling segments of up to 16 MiB per process. Older sessions remain on disk until removed. Traces contain paths, host/session identifiers, durations and error codes, not file contents; review them before sharing. They describe instrumented calls, not raw network packets. A slow kernel call cannot be cancelled by the advisory read scheduler. The scheduler does not change filesystem locking or data durability. The installed launcher embeds the same icon resources as the core executable and the installer sets the Start menu shortcut's icon explicitly.

## Set up a backup

1. Connect the source drive and ensure you can access the destination in Windows Explorer. It may be a fixed/removable drive or network share. Store any network credentials in Windows Credential Manager, not in the project.
2. Select **Nuevo respaldo**, choose the source folder and a destination base directory. For example, `E:\SampleProject` and `\\nas\backups` create `\\nas\backups\SampleProject_BACKUP`. A mapped network drive is converted to its UNC path. A local destination such as `D:\Backups` is also supported; newly created local destination profiles bind the destination volume ID to prevent accidental writes after a drive-letter reassignment. If that drive moves to a different letter, select its new location explicitly.
3. Keep the default stability interval (30 seconds) and automatic I/O block (4 MiB) initially. The profile stores a volume ID, source relative path and, if available, the physical serial fingerprint. Changing the drive letter does not change the backup identity. No marker is written to the source drive.
4. On another computer with access to the same physical backup, choose **Abrir respaldo existente** and select its existing `_BACKUP` folder. Its path may differ on the other computer. This imports the shared project identity; the source drive need not be connected. Profiles can also be exported/imported as JSON.
5. Keep the original data. The verified total only counts fully published or separately preserved conflict versions, not in-progress temporaries.

Removing a profile does not delete any source files or backups. To stop the application, use the tray exit action; closing the window only hides it. Disable **Iniciar con Windows** to stop automatic startup.

## Backup structure

```text
SampleProject_BACKUP/
  VIDEO/...
  AUDIO/...
  .backup-desk/
    project.json       # project identity and versioned shared policy
    disk.json          # optional physical drive fingerprint
    lock               # persistent file; exclusive SMB handle is the lock
    status.json        # recent shared activity and inventory snapshot
    activity.json      # compact heartbeat of the exclusive writer (1.4.2+)
    records/           # per-file SHA-256 verification manifests
    partials/          # incomplete data and checkpoint journals
    conflicts/         # separate verified versions and verified replacement staging
```

Do not edit or delete the metadata, checkpoints, partial files, lock or manifests. Never force-unlock a project by deleting its lock file. The monitor reports remote activity only when recent telemetry and an incompatible lock indicate it. Version 1.4.2 publishes the scanning phase before reconciliation, refreshes compact activity independently of file transfers, and retains the older status.json schema for mixed 1.4.x clients. Offline or stale snapshots are not live status.

### Migration from versions 1.0–1.3

Version 1.4.0 uses the `backup_desk` Python package, `BackupDesk.exe`, `BackupDesk-windows-x64.zip`, the `BackupDesk` Windows startup entry, and `%LOCALAPPDATA%\BackupDesk`.

Close the previous application from the tray, then install the new version manually. Older updaters expect the previous asset/executable name, so this one-time transition is **not** an automatic update from 1.3.x.

At first launch the new application acquires both local application locks and copies settings, client identity, theme, layout, update settings, notification history and logs from `%LOCALAPPDATA%\RodajeBackup` if present. It never overwrites different local state. A completed migration is recorded so that old settings cannot be reimported at every launch. The old directory is retained for manual recovery; its binaries are not copied into the new installation. The installer replaces the Start menu shortcut and removes the old startup registry entry. Do not start the old executable after migration; re-pin the new executable if an old taskbar shortcut remains.

For **existing backups**, the `.rodaje-backup` namespace is retained deliberately. Existing records contain relative conflict paths, and all clients must agree on the same SMB lock and partials. The application opens this directory in place without moving, rewriting or rehashing metadata merely because the application was renamed. **New backups** use `.backup-desk`. If both namespaces exist, it refuses to write rather than guess which one is authoritative. Upgrade all clients to 1.4+ before opening newly created backups; versions 1.3 and older cannot recognize the new namespace. Never rename an active backup's metadata folder manually.

## Queue scheduling and scanning (1.4.2)

The local device probe and source discovery run separately from SMB I/O. Windows device-change messages request a new probe, with periodic polling as a fallback. The UI can show a locally detected volume while the shared identity is still being checked. Only the writer's full identity validation authorizes processing.

Each reconciliation reads the existing manifests once, groups read-only destination metadata by directory and drains the eligible queue without the former 15-second scan deadline. Complete local discovery observations may extend the queue between files; new and changed files still wait for stability and undergo fresh source, destination and handle checks. While idle, periodic full reconciliations remain necessary to detect destination changes, errors, empty directories and manifest changes. An up-to-date profile normally reconciles again within 60 seconds or sooner when local files change. Initial reconciliation of a very large manifest catalog may still be slow on high-latency SMB. No shared inventory or heartbeat grants permission to overwrite or publish a file.

### Folder priorities (1.4.8)

The folder tree has a **Prioridad** column. Each source folder can have rank 0 (highest) through N−1, where N is the number of source folders sharing the same parent. A sole child has no editable rank. All folders default to 0; ties use alphabetical order. Priorities are applied at each ancestor, and direct files in a parent precede subfolders. Only ready files are scheduled: material waiting for stability never blocks another ready folder. Changes affect the next file, not an in-progress copy/read-back. Manual audits use the same ready queue.

Priorities belong to the local profile and are included in profile export/import; they are not automatically synchronized to another computer through NAS telemetry. If the sibling count shrinks, the effective rank is clamped to the available range; the saved preference is retained in case the folder returns. NAS-only historical folders and the synthetic root row cannot be prioritized. The visual sort of any column never changes execution order or writes NAS metadata. Folder column layout has a new settings key to accommodate the extra column.

Starting with 1.4.7, the read-only monitor can fall back to Windows file attributes when a legacy SMB server rejects the handle-based path check. It still rejects reparse points and does not change write authorization. A reported writer is only marked confirmed when the exclusive lock probe indicates occupancy. The monitor footer distinguishes heartbeat, inventory and lock-probe diagnostics.

The compact heartbeat is best-effort telemetry while the writer holds the existing exclusive project lock. The full status remains compatible with 1.4.0/1.4.1. Older observers do not read the compact heartbeat. Logs include the duration of successful reconciliations and the scan UI reports examined files rather than an invented percentage.

## File lifecycle and shared policies (1.5.0)

Upgrade **all** clients before resuming the same project. A project may switch its shared marker to schema 2 when a policy, decision or move is committed. Older clients cannot write to that project; downgrading the marker manually is unsafe. The existing `.rodaje-backup` or `.backup-desk` namespace is kept.

The first successful full scan compares current source paths against historical manifests. Unique SHA-256 matches are checked again against the actual destination before journaled, non-overwriting relocation. Earlier duplicate uploads can be reclaimed after the new manifest and history are committed and the surviving copy is verified. Partials for known moved paths are reclaimed only if they match a prefix of the verified file; unmatched partials are retained. Empty destination ancestors are removed only if they no longer exist in the source. Ambiguous matches and case-only path changes are visible for review and are not automatically mutated. Identical content is evidence for reconciliation, not proof of the user's original intent: if separate identical files must remain independent, disable automatic move detection.

In **Avisos y errores > Conflictos**, the tree shows paths from the root, with sortable columns, multi-selection, a select-all checkbox in the Name header, and recursive folder choices. Both folder trees support expand/collapse all. All file/folder tables share native row selection and a faint last-current-cell outline; clicking blank space clears both. Edit the action in one selected row to propagate compatible choices. Apply decisions explicitly. Automatically kept discrepancies remain visible with disabled action controls. Decisions and shared policy edits can be submitted by an observer; they are recorded in the request inbox and revalidated by a writer with the actual source and exclusive lease. In 1.5.1, the initial receipt confirms registration, not successful execution. A request remains in the shared inbox until a complete reconciliation is recorded and the matching inventory is published. Both clients monitor the inbox independently, retain the requested action, and disable conflicting edits until confirmation. A pending policy is visible read-only; reopening it does not revert to the old values. An idle writer polls for requests independently of source changes and the periodic full scan. An active transfer finishes its current file before reconciliation. The shared submission lock serializes requests without taking the long-held writer lock. In 1.5.2, an observer never opens the exclusive writer lock. Remote activity is advisory telemetry, not ownership confirmation. Identity, activity and inventory reads have independent bounded slots; published snapshots carry project identity, and a successfully read complete inventory does not become invalid solely because its heartbeat is newer. Observer metadata reads allow concurrent write/delete sharing on Windows, including the compatibility path. Read errors preserve historical rows, and the writer revalidates every request under its exclusive lease. In 1.5.3, the engine and UI share a two-read advisory budget per normalized backup path and process; completed slow reads recover with a shorter bounded cooldown. Complete historical remote snapshots with a matching identity can be used to prepare decisions locally. Sending is disabled while the shared inbox is known to be unconfirmed; submitted decisions still require a current matching inventory token and policy before enqueueing, and the writer independently revalidates them under its exclusive lease. Explicit identity mismatches and incomplete inventories remain locked. Manual-conflict idle polling is independent of full reconciliation. Update both clients together; mixed draft candidates are not supported.

The profile dialog offers modified-file policies (keep both, verified replacement, ask) and deleted-file policies (ask, keep, delete). Defaults are keep both and ask. Policy changes are retroactive to unresolved discrepancies; stale decisions are invalidated. Historical multi-version manifests without sufficient checksums can require manual review; displaced legacy primaries lacking a recorded hash remain in recovery. No blanket purge of historical variants is performed. Keep independent copies before enabling destructive policies.

The per-project `.bckignore` uses Git-style patterns; the last matching backup rule overrides all optional nested `.gitignore` rules, including explicit inclusion inside an ignored directory. Rules cannot override reserved metadata or unsafe path checks. Ignored files are not treated as deleted. The editor previews backup rules; nested Git rules are evaluated during real scans. Shared rule blobs and policies are stored in the destination metadata, not on the original drive.

## Safety model and limitations

- The source is opened for reading only. Windows sharing restrictions reject concurrent incompatible writers; the engine waits for stable size/mtime. A closed file may still be incomplete (for example, an interrupted camera-card ingest). For critical ingestion, stage files outside the monitored folder and move completed files into it.
- Each 64 MiB extent is checkpointed after flushing its data. Resume reconstructs the complete source hash locally; normally it reads only the last committed remote extent and any uncommitted suffix before resuming the write. A damaged or incompatible journal falls back to comparison. The final temporary file is always independently read back in full and checked before non-overwriting publication. Checkpoints alone are not evidence of final integrity.
- Normal rescans use registered size and modification timestamps for speed; **Verificar todo** performs full auditing to detect changed content with identical metadata. Verification reads back from the destination; network storage can consume roughly twice the network traffic of the original material.
- Concurrent access requires the same underlying filesystem to enforce exclusive file opens and non-overwriting publication across all clients. SMB shares and local Windows filesystems are the intended backends; independently synced cloud folders, copies on separate drives and filesystems that do not honor these semantics cannot coordinate reliably. Test network storage on your actual server from two Windows clients. The Linux tests exercise local filesystem semantics and injected faults, not real Windows SMB sessions.
- A failed data I/O abandons the current write session; the next cycle acquires a new lock and reconciles manifests before resuming. Only an explicit lifecycle policy or revalidated manual decision authorizes replacement/deletion; ordinary publication remains non-overwriting. Inventory and heartbeat are advisory atomic JSON publications without a durability flush; verified manifests, project identity and checkpoints retain their durability operations.
- The monitor polls the project marker, inventory, heartbeat and lock independently with bounded in-flight requests. It keeps historical data when a request fails, marks uncertainty explicitly and does not infer a live transfer solely from lock occupancy. A disconnected observer cannot receive new progress until it can access the storage again.
- A backup is not a substitute for multiple independent copies. A single NAS may fail or lose data, and a flush cannot guarantee survival of a server or disk failure. Do not delete the only original after seeing 100% in the app.
- Long SMB calls can block until the OS times out; animation is not proof of network progress. Automatic recovery does not guarantee uninterrupted operation. Do not edit the backed-up files with other software.
- Use supported, patched SMB servers and a private network or trusted VPN. The application does not configure routers, firewalls, SSH, VPNs or NAS accounts, and does not depend on Tailscale.

## Validate with two Windows computers

Use synthetic files in an isolated test folder, never the only copy of valuable data. From a source checkout with dependencies installed, test the server's exclusive locks:

```powershell
# Computer A
.\.venv\Scripts\python.exe tools\smb_probe.py hold Z:\ --seconds 60
# Computer B, while A holds the lock
.\.venv\Scripts\python.exe tools\smb_probe.py try Z:\
# Repeat after A releases: must succeed
.\.venv\Scripts\python.exe tools\smb_probe.py publish Z:\
```

The concurrent attempt must report `OCUPADO`, then `LIBRE` after release. The publish probe must preserve the existing target. Remove only the isolated `.backup-desk-smb-probe` directory after testing, when no probe is running.

Also verify:

- Independent SHA-256 of source and final files (`Get-FileHash`).
- No copying during an open writer, even after the stability interval.
- Recovery after app/PC restart, drive-letter change and network interruption.
- Partial/checkpoint reuse after moving the source drive to the other computer; monitor progress on the first computer without the drive.
- Default non-overwrite behavior, manual deletion decisions, and opt-in verified replacement/deletion on disposable files. Check retroactive moves, interrupted transactions and shared policy changes.
- Tray controls, light/dark theme, startup, and release update behavior.

## Development and releases

`backup_desk/engine.py` implements the engine, `platform_io.py` the platform I/O, `config.py` profiles and metadata namespace resolution, `checkpoints.py` the resumable journal, `migration.py` local state migration, `ui.py` the Qt interface, and `updater.py` the release updater. `tests/` includes regression tests and Qt tests. `tools/smb_probe.py` is an isolated SMB diagnostic.

The local configuration and logs are under `%LOCALAPPDATA%\BackupDesk`. Never commit settings, credentials, personal paths, media, NAS metadata or generated binaries. Keep public examples generic and audit the Git history before making it public.

Version numbers live in `backup_desk/__init__.py`. `.github/workflows/windows.yml` builds Windows x64 on pushes to `main`, pull requests and stable SemVer tags. Pushing a tag matching the source version (e.g. `v1.4.0`) creates a draft release containing the ZIP and the graphical `BackupDesk-Setup-windows-x64.exe`, both with SHA-256 files, plus source and build metadata and the verified official Qt/PySide source archives after successful tests/build. Review the bundled source manifest and third-party notices according to the maintainer checklist before publishing the draft. CI uses the selected Python 3.12 x64 interpreter, pinned primary dependencies, minimal PySide6 Essentials, and NSIS to wrap the exact ZIP. It tests the frozen GUI, installs the setup silently on the disposable runner, checks that it does not start the app, verifies the installed binary, tests refusal of silent setup while the GUI is running, reinstalls with a local state sentinel, and exercises the uninstaller without removing that sentinel. The CI package embeds its public repository name. Official packaged installations use the fixed `the-33/backup-desk` stable channel; **Buscar actualizaciones** checks immediately, and **Opciones de actualización** controls automatic polling. Source/custom builds can optionally configure a trusted `owner/repository` in the advanced options. Automatic checks run at startup and every three minutes, with backoff for GitHub throttling. Update progress stays silent in the tray unless the user opens it; a separate Windows helper hands off the tray icon while App is replaced and restores the previous window/tray mode. Updates initiated by 1.4.4 use the old updater; updates initiated by 1.4.5 or later use the window/tray-aware progress flow. Both executable files identify themselves as Backup Desk in Windows product metadata; the internal core executable name is retained for compatibility.

The updater checks public stable releases, verifies the GitHub asset digest and expected package layout/version, stages locally, drains the current file including verification, and swaps the installed application after exit. A failed immediate start triggers an attempted rollback. Previous binaries and update logs remain local; this is not a substitute for code signing or a guarantee against every startup failure. Releases of private repositories are not supported by this updater.
