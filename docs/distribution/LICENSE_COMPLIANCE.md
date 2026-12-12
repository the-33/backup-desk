# Distribution review record

This is a technical checklist, not a legal certification. Do not publish a draft until its actual source and binary obligations have been reviewed.

## Evidence produced by the 1.4.4 build

- GPL-3.0-only project source at an exact commit; GPL/LGPL texts and third-party notices shipped.
- Qt/PySide6/Shiboken6 official x64 wheels pinned to hashes published on PyPI; retained DLL/PYD files matched individually. Upstream release archives and public build instructions are identified in `CORRESPONDING_SOURCE.md`.
- Windows Universal CRT and API sets are provided by Windows 10/11; the separate Microsoft Visual C++ x64 runtime is obtained directly from Microsoft by setup/updater if required, not redistributed by Backup Desk. No local copies of these runtime DLLs are allowed in the archive. `RUNTIME-REQUIREMENTS.json` records every removed copy and the minimum version for each required DLL. `check-runtime.ps1` checks the native system files. `ensure-runtime.ps1` validates the downloaded executable’s Authenticode signature and publisher before requesting elevation; no forced reboot. The CLR launcher uses Windows .NET Framework, not redistributed binaries. Microsoft download: https://aka.ms/vc14/vc_redist.x64.exe. See https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment and https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/.
- Native file SHA-256 inventory, OpenSSL version gate, offline ZIP audit, frozen GUI/TLS smoke tests, installer lifecycle CI checks. No unreviewed binaries are uploaded as public CI artifacts; tagged builds create a draft directly.

## Additional 1.5.0 dependency

- Review pathspec 1.1.1 (MPL-2.0), preserve its original LICENSE and make the corresponding release source available. It is a pure Python dependency; its absence from the native PE inventory does not imply it is absent from the bundled application.

## Maintainer release gate

1. Check both package SHA-256 files, ZIP audit, Windows smoke/installer tests and the exact source commit.
2. Verify complete corresponding source and required notices for all included components, including upstream wheel-specific patches/configuration if any, statically linked/transitive libraries, and upstream build scripts. Record the evidence or obtain/mirror missing material. A match with a published wheel does not prove complete corresponding source. See `CORRESPONDING_SOURCE.md` and `THIRD_PARTY_NOTICES.md`.
3. Verify on disposable Windows systems with runtime present and missing/outdated: setup/current updater provision before replacement; legacy updater rollback and detached provisioning, automatic retry, cancellation, reboot-required handling and preservation of local state. CI exercises the legacy helper with a simulated unavailable prerequisite and stubbed provisioning, not a real UAC acceptance/cancellation. The previous five-second startup failure window is inherent in the old helper; do not claim the transition is validated until real Windows tests pass.
4. Review the draft release text (including direct source links and Microsoft runtime requirement) and publish only after the remaining review is satisfied. Keep source availability alongside each binary release. Preserve the evidence with the release.
