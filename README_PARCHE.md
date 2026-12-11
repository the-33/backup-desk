# Backup Desk 1.4.0 — preparation for public distribution

This patch changes only licensing, documentation, build provenance and release CI. No application source, profiles, installed binaries or NAS metadata are changed. It is not a new application version. Apply on the already migrated 1.4.0 source repository. No need to close the running application or rebuild the local installation.

1. Extract this ZIP directly into the repository root, preserving paths and replacing files.
2. Run `.\.venv\Scripts\python.exe -m pytest -q` (expected 120 passing on Windows with Qt).
3. Review `git status --short` and `git diff`. Stage `LICENSE`, `licenses/`, `THIRD_PARTY_NOTICES.md`, `tools/release_notices.py`, `tests/test_release_notices.py`, `build.ps1`, `.github/workflows/windows.yml`, `README.md`, and `CHANGELOG.md`. README_PARCHE.md is local only; if previously tracked, review its diff explicitly.
4. Commit, push main, and validate the private CI run. Download the artifact; review `BackupDesk-source-info.md`, `BackupDesk-build-dependencies.json`, and the contents of the binary ZIP (LICENSE, licenses/, SOURCE.md, THIRD_PARTY_NOTICES.md). The source URLs represent upstream releases, not proof of matching build patches. Follow the checklist in THIRD_PARTY_NOTICES.md before distributing binaries. Do not publish the prior pre-license artifact.
5. A matching version tag triggers a draft release (not a public release). Publish it only after confirming license and corresponding source obligations and checking the artifact. The updater does not consume drafts.

The GPLv3 license applies to Backup Desk's own code. It permits commercial distribution under its conditions. Qt, PySide6, CPython, PyInstaller and other bundled components keep their own terms.

Validation here: 108 tests pass; the Qt test module is skipped without PySide6. The actual Windows packaging step and audit of third-party binary provenance must still be validated on the private CI runner.
