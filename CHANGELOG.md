# Changelog

## 1.5.3 — Bounded shared-storage reads and Windows icon consistency

- Bound asynchronous advisory reads to two in-flight operations per normalized backup destination and process, shared between the engine and request UI. Keep destinations independent, never queue blocked threads, retain channel caches and discard results from obsolete slot generations. Retry slow completed reads sooner, without cancelling kernel I/O or changing the writer lock.
- Avoid duplicate common-ancestor checks when locating the metadata namespace and avoid redundant directory creation/checks for existing directories during scans. Actual directory creation, destructive operations, lease validation, durable manifests, checkpoints and SHA-256 verification retain their checks.
- Allow local preparation of decisions from a complete, matching historical remote snapshot. Explicit identity mismatches and incomplete inventories remain locked. Disable sending when the shared inbox is unconfirmed; submission re-reads current tokens and policy and the source owner revalidates under the exclusive lease. Distinguish processed requests awaiting confirmation from ongoing execution.
- Integrate optional local I/O diagnostics (`BACKUPDESK_IO_DIAG=1`), with four rolling 16 MiB segments per process, disabled by default. Previous process sessions are retained for analysis.
- Copy the existing core icon resources into the Windows runtime launcher and specify the core icon in the Start menu shortcut on installation and subsequent updates. The build verifies the icon resources; installer CI checks the shortcut. No change of branding or new runtime dependency.
- Intermittent storage stalls have been reproduced outside Backup Desk while a writer was running, but not consistently; the exact cause remains unproven. This release reduces advisory contention and improves recovery; do not claim that Windows/SMB timeouts are eliminated. Upgrade all participating clients together after Windows build, draft audit and two-client smoke tests.

## 1.5.2 — Independent observers and shared storage resilience

- Remove all observer probes of the exclusive project lock. Writer ownership remains exclusively OS-enforced; remote activity is advisory. Embed project identity in snapshots and read inventory, activity and identity independently with bounded retry/cooldown. A fresh read of a complete inventory is not invalidated solely by heartbeat age.
- Preserve atomic metadata replacement and use share-all Windows read handles, including the compatibility fallback and observer inbox/receipt reads. Never weaken the writer's manifest, checkpoint, lock or source checks. Retry transient catalog descriptor errors only after revalidating the lease; missing manifests after an error abort reconciliation.
- Distinguish manual decisions from pending I/O and avoid full NAS scans every two seconds. Poll requests independently and wake for changes. Preserve historical rows during interrupted reads with explicit uncertainty.
- Capture select-all target at press and apply once on release; ignore duplicate native QWindow delivery in the selection guard. Delegate the inactive reference to the current Qt focus style.
- Validate real Windows/SMB behavior and Qt appearance before publication; kernel I/O timeouts remain outside application control.

## 1.5.1 — Shared request confirmation and consistent table UX

- Separate request submission, registration, reconciliation and published-inventory confirmation. Retain the immutable inbox entry until the writer has published the matching inventory; recover this boundary after interrupted publication. Serialize shared requests with an independent short submission lock and reject decisions from obsolete inventory rows.
- Wake an idle writer on remote requests without waiting for source changes or the periodic full reconciliation. Observe shared request state independently of the UI thread, retain pending policy/decision intent locally and show it on both clients. Prevent further edits until confirmation; show pending policy values read-only and preserve the selected action while it is being applied.
- Unify row selection and last-current-cell outlines across tables. Clear selection and current index only when clicking blank table space, retain the last-current marker on outside clicks. Add conflict header select-all and folder expand/collapse-all controls; paint disabled action combos with a muted palette.
- Poll remote inventory more frequently with bounded asynchronous reads. Retry transient EINVAL/EBADF on the writer's project marker read with a fresh descriptor and revalidated lease; never interpret an uncertain missing marker as permission to initialize it.
- Add regression tests for idle request wakeup, competing requests, publication interruption, obsolete decisions, visible pending states, selection and transient metadata reads. Windows/Qt and two-client SMB acceptance remain required before release. Upgrade all test clients together; the 1.5.0 draft must not be published.

## 1.5.0 — Storage-independent lifecycle management

- Complete the release integration of stages A–D and 1.4.10. Reclaim a verified redundant move copy only after committing the new manifest and history; recover cleanup after interrupted unlink. Remove known matching partial prefixes and their hints, retaining mismatches. Remove only empty destination ancestors absent from the source.
- Flag case-only path changes for review instead of creating a second file with the same case-insensitive manifest key. Ambiguous moves and insufficient historical version manifests remain conservative review cases.
- Update documentation, migration and version consistency tests. Actual Windows/SMB acceptance and distribution audit remain required.

### Stage D

- Reuse the existing warnings/errors tab for a hierarchical conflict tree, including file/folder actions, native multi-selection, recursive bulk choices, sortable columns, disabled automatic actions and visible ambiguous moves. Preserve staged choices by content token and policy revision, expansion, scroll and selection across refreshes and profile switches; do not remove rows on incomplete observations.
- Add profile policy and exclusion editor at creation and editing, with shared settings, explicit destructive-policy confirmation, pattern validation and a per-path `.bckignore` preview. Nested Git rules remain evaluated by the engine during scanning.
- Submit policy changes and manual decisions through an immutable shared request inbox, independent of the current writer lock. The actual source owner consumes requests after transaction recovery and before a complete scan. Record acknowledgements, prevent stale-policy requests, and make policy commit replay safe. A receipt acknowledges registration, not successful execution; actual conflicts remain until the inventory confirms resolution.
- Keep storage request I/O off the Qt UI thread, retain pending request identifiers locally, and prevent updater handoff during submissions. Existing source/data durability and exclusivity safeguards remain in place. Qt/Windows CI and real storage acceptance remain release gates. Stage D was an intermediate build.

### Stage C

- Reevaluate missing and modified records under the current shared policy, including previously verified conflict variants. Keep automatically conserved discrepancies visible; bind explicit decisions to source signature, manifest and policy revision.
- Add restartable delete and replacement transactions under the exclusive lease, with verified staging, persistent intent, recovery before scanning, manifest update and committed history before reclaiming old data. Never overwrite an untracked primary or delete an ambiguous legacy version history. Retain displaced legacy primaries lacking a historical checksum in recovery.
- Expose conflict rows and a lease-bound decision submission API for the next UI stage. Stage C was an intermediate build; actual Windows/SMB acceptance remains required.

### Stage B

- Execute unique, canonical, SHA-256-confirmed moves under the exclusive lease, using a persistent intent and no-replace namespace changes. Recover interrupted moves before normal scanning and transfer.
- Reconcile already published duplicates by preserving redundant content in the internal recovery area, with a persistent history. Leave ambiguous matches, conflicting manifests and partials untouched.
- Switch the shared marker to schema 2 before the first move, blocking incompatible public clients. Automatic deletion/replacement and conflict/policy UI were added in subsequent stages.

### Stage A

- Shared versioned policy model with immutable `.bckignore` rule files and atomic policy commits; schema-1 projects retain conservative defaults.
- Git-style rules and optional nested `.gitignore` evaluation with explicit backup-rule precedence. Excluded historical records remain backed up and are not classified as deleted.
- Retroactive, advisory SHA-256 reconciliation of historical manifests, including candidate moves, duplicate candidates, unknown/ambiguous matches and actual missing paths. Candidate new uploads are deferred pending the transactional executor.
- Stage A was read-only reconciliation; execution and UI were added in subsequent stages.

## 1.4.10 — Storage-independent monitoring and recovery

- Accept local fixed/removable destinations alongside mapped drives and UNC shares. Bind newly created local destinations to their volume ID; keep existing shared identities and metadata namespaces. No VPN or topology-specific dependency.
- Separate bounded observer I/O channels and coalesce asynchronous inventory publication under the writer lock. Preserve previous inventory during reconciliation, distinguish delayed/unknown telemetry and track observation latency. Remove explicit durability flushes only from advisory heartbeat and inventory JSON.
- Abandon a failed data I/O session, preserve the original exception, reacquire the exclusive project lock on the next cycle and retain durable checkpoints, manifests and complete SHA-256 verification. Record slow writes/flushes.
- Show historical rather than instantaneous progress when the engine or remote transfer stops updating. Add simulated blocked I/O, recovery, local destination and concurrency regressions. Real Windows SMB validation remains required.

## 1.4.9 — SMB observer resilience

- Read replaceable telemetry through direct Win32 handles with ordinary UNC spelling and read/write/delete sharing; retain checked fallback. Probe lock occupancy without CRT descriptors or writes.
- Preserve last known remote progress when telemetry is delayed or unreadable and the lock remains occupied; never label it live without fresh telemetry. No changes to exclusive writer locks or verification.

## 1.4.8 — Hierarchical folder priorities and desktop polish

- Add local per-profile folder priorities (0 through sibling count minus one, default 0). Equal ranks use alphabetic folder order; files directly in a parent precede its child folders. Apply changes between ready files, without interrupting or bypassing verification.
- Add priority dropdowns and independent numeric/text sorting of sibling folders; file and NAS inventory columns also sort by their underlying values. Retain expansion and current cell through refresh.
- Render softer active rows, stronger current cells and a faint current-cell marker after deselection. Draw progress bars horizontally using the native Fusion style.
- Embed automatic download/preparation progress in the sidebar; only show the automatic helper window after the old application exits. Keep the existing tray-click progress and rollback handoff.
- No changes to the lock, checkpoints, manifest format or non-overwriting publication.

## 1.4.7 — Legacy SMB telemetry and native table selection

- Recover read-only heartbeat and inventory on legacy Windows SMB paths when handle-based `lstat()` fails with invalid-handle or unsupported-operation errors. Consult Win32 file attributes as an alternative, reject reparse points, and retry transient read failures. Keep all writer, manifest, checkpoint and exclusive-lock safeguards unchanged.
- Keep a fresh heartbeat timestamp visible even when the full inventory is slightly newer; report an indeterminate lock probe explicitly rather than claiming confirmed activity.
- Restore native Fusion row selection, clear selection when clicking outside a row or leaving the application, and prevent refresh from reviving a cleared selection. Folder rows use 28/24/20 logical-pixel minimums by depth, without changing native column sizing.
- Remove the explicit Qt display-name suffix from the window title; retain the executable product metadata and updater.

## 1.4.6 — Remote telemetry, ETA and desktop polish

- Restore per-cell selection and native progress-cell painting; retain selected columns through refreshes, use taller first and second folder levels, and soften inactive selection using the Windows accent.
- Read shared telemetry using a compatibility fallback, track advancing remote timestamps even when clocks differ, publish only committed inventory timestamps and report publication failures. Test mixed-version writer/observer transitions and independent remote rates.
- Compute partial ETA from known phase moving averages before the first verification sample; show missing phases explicitly and include them once measured. Use moving averages for current-file ETA.
- Give the launcher and frozen core matching Backup Desk product metadata and version resources, preserving the executable names and legacy upgrade entry point.
- Preserve the 1.4.5 updater and release-source automation; no changes to backup manifests, checkpoints or write authorization.

## 1.4.5 — Monitoring, statistics, folder tree and update experience

- Poll stable releases every three minutes with rate-limit backoff; fix the feed for official builds and separate checking from advanced settings. Show download and staged installation progress in a non-modal window only when visible or requested from the tray. Maintain an independent tray icon during replacement, preserve launch mode and log/recover failed swaps.
- Read shared telemetry with delete sharing on Windows; decouple diskless monitoring from device enumeration, reconcile heartbeat and inventory timestamps independently, preserve previous inventory during incomplete reconciliation, and distinguish announced remote activity from confirmed SMB lock occupancy.
- Retain measured copy/read-back rates and total ETA across local restarts; use moving averages and separate live graph series. Estimates are advisory, not a basis for skipping verification.
- Expand the folder hierarchy to arbitrary depth, preserve per-profile expansion and identify historical verified records absent from a complete source inventory; highlight conflicts without changing backup semantics.
- Add telemetry, metrics, update progress, hierarchy and isolated Windows updater integration regressions; provide a two-client SMB lock probe. The physical NAS validation remains a real two-computer test.
- No changes to the runtime distribution policy, SHA-256 verification, checkpoint format or write authorization.

## 1.4.4

- Automatically provision the official, Authenticode-validated Microsoft Visual C++ x64 runtime if required, without bundling its binaries or forcing a reboot.
- Windows CLR launcher preserves the legacy `BackupDesk.exe` entry point; missing-runtime legacy updates request provisioning separately and return a startup failure for the existing rollback. Pause automatic polling until provisioning succeeds or the user retries.
- Current updater preflights runtime before draining the active backup; graphical and ZIP installers also provision before replacing App.
- Add Windows CI launcher/legacy rollback checks and retain the distribution source review gate. No backup engine or inventory format changes.

## 1.4.3 — Distribution provenance and system runtimes
- Use Windows UCRT/API sets and the independently installed official Microsoft Visual C++ x64 runtime; remove local copies and check prerequisites before installation or future updates.
- Pin and audit the official Qt wheels, record retained binaries and removed runtime files, and verify the release archive.
- Document corresponding source and review requirements; create drafts without public CI binary artifacts.
- No changes to backup engine, profiles, checkpoints, shared inventory or UI.

## 1.4.2 — Continuous queue and remote activity
- Drain the pending queue without the former 15-second rescan deadline; merge complete local discoveries between files.
- Read each existing manifest once per reconciliation and group read-only destination metadata by directory. Preserve full write-time checks, SHA-256 verification, checkpoints and exclusive locking.
- Probe local devices independently of NAS access and wake on Windows device changes, with polling fallback.
- Publish scan activity before reconciliation; add a compact heartbeat and keep the shared snapshot schema compatible with 1.4.x.
- Report examined files and scan duration; clarify update errors for private or unpublished repositories.
- Fix pruning of unreachable OpenSSL dependency groups and reject unexpected crypto runtime versions; strengthen Windows TLS and running-installer CI checks.
- No migration of existing NAS metadata or partials. Historical metrics and the folder-tree redesign are deferred to the next iteration.

## 1.4.1 — Installer lifecycle and first automatic update trial
- Detect running Backup Desk before graphical setup; request normal tray exit, never force termination.
- Separate payload installation from optional launch on the Finish page; silent setup never launches.
- Localize installer errors and offer direct access to failure logs.
- Register a per-user uninstaller; remove only installed App, startup entry and shortcut, preserve local state and NAS data.
- Exercise fresh installation, reinstall and uninstall in Windows CI. Preserve the ZIP asset and update protocol.
- No changes to the backup engine, shared metadata format or checkpoints.

### 1.4.0 publication refinement

- Use Python 3.12 x64 explicitly in CI and pin primary build dependencies.
- Use PySide6 Essentials and prune unused Qt features with PE import checks.
- Collect additional versioned upstream notices and validate the frozen GUI.
- Build a standalone per-user NSIS installer from the exact portable ZIP; test silent installation on CI.
- Retain the ZIP asset name and update protocol. No backup-engine changes.

## 1.4.0 — Public release preparation
- License project code under GPL-3.0-only; include third-party notices and exact build provenance in distribution packages. Generate release drafts for manual redistribution review and use Node 24 CI actions.
- Rename Python module, executable, distribution archive, local application directory and startup registry entry to Backup Desk.
- Copy legacy local state once under both application locks; preserve old files and reject conflicting state.
- Reuse the existing NAS metadata namespace for legacy backups, including locks, records, conflicts and checkpoints; use `.backup-desk` for new backups. Fail closed if both namespaces are present.
- Align installer, updater and GitHub Actions with the new names. This transition requires manual installation from 1.3.x.
- Replace private examples with generic documentation and fixtures; add migration/namespace regression coverage.

## 1.3.4 — Native tray badge rasterization
- Preserve solid light and dark outline pixels at native icon sizes instead of antialiasing away the one-pixel ring.
- Retain the original strict Qt test and extend it to the dark ring and 40 px; add independent geometry tests.
- No changes to the backup engine or notification policy.

## 1.3.3 — Quiet scans and visible tray badge
- Increase the status badge at native tray sizes and add a dark outer edge and light inner ring. Preserve the original application icon.
- Notify only at the first nonempty locally completed backup, and after new or changed verified content. Deduplicate using relative paths and existing SHA-256 manifests, independently of scan phases and audit timestamps.
- Persist notification history per local profile/identity/destination across restarts. Routine scans, remote observations, empty inventories and automatic startup are silent.
- Add notification regression tests and an offscreen Qt badge pixel test. Backup engine and NAS metadata unchanged.

## 1.3.2 — Theme and tray feedback
- Replace font-only widget style sheets with native Qt fonts; refresh existing widget palettes on live theme/accent changes.
- Add NAS availability pilot, clearer text hierarchy and separators, and vivid Windows-accent activity stripes.
- Add status overlay to the existing tray icon, native hover summary and a live context menu with verified progress, transfer/phase speed and ETA.
- Prioritize profiles with errors/active operations; pin the displayed profile while the tray menu is open. No stale transfer rates or ETA.
- Add pure presentation tests and Qt regression tests for theme transitions and tray controls. Backup engine and metadata unchanged.

## 1.3.1 — Stable activity layout
- Give animated status text a full-width, non-wrapping line; its size hint no longer changes panel geometry.
- Move the compact activity bar under the explanation and retain its layout space when idle.
- Use muted Windows-accent stripes with modest RGB contrast and slower motion in both themes.
- Add Qt regression coverage for dot frames, narrow layouts, theme colours and idle transitions.

## 1.3.0 — Durable checkpoints and activity polish
- Record per-64 MiB SHA-256 checkpoints in a compact, flushed NAS-side journal; resume by hashing the original locally and rereading only the last committed extent and unrecorded suffix in the normal case. Legacy and damaged journals fall back to prefix comparisons.
- Full independent SHA-256 read-back remains mandatory before publication; locate mismatching extents, repair only those and reverify the complete file.
- Configurable 1/4/8/16 MiB IO size; shared checkpoint interval remains fixed and project identity unchanged.
- Compact high-contrast animated stripes beside the phase text, animated dots, and distinct checkpoint, remote comparison and repair states.
- Regression tests instrument actual partial read/write byte counts and cover torn journals, stale metadata, damaged checkpoints, and interrupted repairs.

## 1.2.0 — Backup Desk
- Generic product name; retain existing installation, executable, module, release asset and NAS metadata identifiers for compatibility.
- Classic Qt widgets, neutral light/dark palettes, Windows accent, a single executable icon, adjustable splitters and table columns, and persistent layout.
- Compact speed plot with labeled axes and activity indicators; separate copy, partial validation, existing-file validation, publishing and manifest phases.
- Prevent false remote-writer reports: only lock acquisition conflicts are classified as project contention; check recent status, persistent client identity and actual SMB lock before indicating remote activity.
- Explicit SMB credential conflict state; no automatic deletion of locks, original files or partial backups.
- Regression tests for verification before publication and resumption after interrupted verification.

## 1.1.0
- Improved native Qt dashboard, light/dark/system themes, speed chart, roll progress, and estimated remaining copy time.
- Faster telemetry and separate read-only source discovery while transferring.
- Volume recognition independent of drive letter, optional physical serial fingerprint shared on NAS, and source-handle validation.
- Stable GitHub release updates with SHA-256 verification, drain current file before restarting, and preservation of old installation.
- Windows CI, versioned tags, release archive and standalone installer.

## 1.0.0
- Initial automatic, non-destructive, resumable backup with shared NAS metadata.
