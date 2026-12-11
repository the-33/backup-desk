# Distribution review record

This is a technical checklist, not a legal certification. Do not publish a draft until its actual source and binary obligations have been reviewed.

## Evidence produced by the 1.4.3 build

- GPL-3.0-only project source at an exact commit; GPL/LGPL texts and third-party notices shipped.
- Qt/PySide6/Shiboken6 official x64 wheels pinned to hashes published on PyPI; retained DLL/PYD files matched individually. Upstream release archives and public build instructions are identified in `CORRESPONDING_SOURCE.md`.
- Windows Universal CRT and API sets are provided by Windows 10/11; the separate Microsoft Visual C++ x64 runtime is installed by the user from Microsoft, not redistributed by Backup Desk. No local copies of these runtime DLLs are allowed in the archive. `RUNTIME-REQUIREMENTS.json` records every removed copy and the minimum version for each required DLL. `check-runtime.ps1` checks the native system files before installation. Microsoft download: https://aka.ms/vc14/vc_redist.x64.exe. See https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment and https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/.
- Native file SHA-256 inventory, OpenSSL version gate, offline ZIP audit, frozen GUI/TLS smoke tests, installer lifecycle CI checks. No unreviewed binaries are uploaded as public CI artifacts; tagged builds create a draft directly.

## Maintainer release gate

1. Check both package SHA-256 files, ZIP audit, Windows smoke/installer tests and the exact source commit.
2. Verify complete corresponding source and required notices for all included components, including upstream wheel-specific patches/configuration if any, statically linked/transitive libraries, and upstream build scripts. Record the evidence or obtain/mirror missing material. A match with a published wheel does not prove complete corresponding source. See `CORRESPONDING_SOURCE.md` and `THIRD_PARTY_NOTICES.md`.
3. Confirm Windows runtime prerequisites on test computers before upgrading from 1.4.0–1.4.2; those updaters predate the runtime check. The new installer and 1.4.3+ updater check the prerequisite before replacing the current application.
4. Review the draft release text (including direct source links and Microsoft runtime requirement) and publish only after the remaining review is satisfied. Keep source availability alongside each binary release. Preserve the evidence with the release.
