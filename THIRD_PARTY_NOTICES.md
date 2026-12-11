# License and third-party notices

Backup Desk's own code is licensed under GNU GPL version 3 only (SPDX: GPL-3.0-only). See LICENSE. Copyright (c) 2026 Backup Desk contributors. No warranty is provided, as described in the license.

The official application is provided free of charge. The GPL permits commercial redistribution on its terms. Third-party components remain subject to their own licenses and copyright notices.

- Qt and Qt for Python (PySide6 and Shiboken6): the community editions, used under their GPLv3-compatible terms; where components are LGPLv3 or permissively licensed, their original notices and rights remain applicable. See https://doc.qt.io/qtforpython-6/ and https://doc.qt.io/qt-6/licensing.html. Qt third-party notices: https://doc.qt.io/qt-6/licenses-used-in-qt.html. PySide third-party notices: https://doc.qt.io/qtforpython-6/licenses.html. Copyright belongs to The Qt Company and the respective contributors and other authors.
- CPython: Python Software Foundation license and other licenses in the CPython distribution, https://docs.python.org/3/license.html.
- PyInstaller: GPL-2.0-or-later with its bootloader exception, and Apache-2.0 for specified files; see https://pyinstaller.org/en/stable/license.html and the actual COPYING file for the version used. The exception permits distribution of the generated application under its own license.
- OpenSSL: Apache-2.0 for OpenSSL 3; CI records the CPython runtime version and retrieves its upstream LICENSE.txt. Review any separately bundled OpenSSL binaries against their exact build provenance. See https://www.openssl.org/source/.
- Microsoft Visual C++ / Universal CRT: see the CPython Windows CRT notice and https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files. Review the origin of each bundled runtime DLL and applicable redistribution permission; the GPL does not grant these rights. Windows system runtime components are not licensed by this project.
- NSIS graphical installer: zlib/libpng license for the NSIS core and zlib compressor, with original NSIS distribution license and compiler version in licenses/NSIS. See https://nsis.sourceforge.io/License. Installer script is included in our source.
- Mesa llvmpipe (`opengl32sw.dll`) and unused Qt PDF/Quick/QML/Virtual Keyboard are removed when not required by the retained PE binaries. Backup Desk uses raster Qt Widgets. If a future build reintroduces any such component, review its licenses and sources again.
- Other bundled components (including Qt plugins, native runtime libraries and Python standard-library extensions): see their original notices, versions and source where applicable. Do not assume the application's GPL replaces these terms.

CI also collects upstream Qt module license/attribution files from the exact version tags, CPython Windows notices and the OpenSSL license. This is supplementary evidence, not proof that all wheel-specific build configurations, third-party notices and redistribution permissions have been satisfied.

The binary build contains LICENSE, licenses/, SOURCE.md and BUILD-DEPENDENCIES.json generated using its actual build environment. The GPL and LGPL texts are included. The source manifest links to the exact upstream release versions and to the application's source commit when built in GitHub Actions. A build-environment inventory is not proof of the licensing of every bundled binary.

## Release maintainer checklist (before making binaries public)

1. Review the exact build's SOURCE.md, native file inventory and copied notices. Check source archives are reachable at no charge and correspond to the actual wheels/binaries, including any downstream patches, source build scripts and configuration. If needed, obtain and host the missing corresponding source and instructions. Maintain equivalent source access for as long as required by the license (GPLv3 section 6(d)). The release's exact application source and build scripts must also be public.
2. Review notices and copyright statements for every bundled component, including Qt and Qt for Python transitive components, Python extensions (e.g. OpenSSL if bundled), Microsoft runtime DLLs, and PyInstaller. Include any missing notices and verify redistribution terms; upstream links alone are not a substitute for notices required in the distribution. If a necessary license or source cannot be established, do not publish the binary.
3. Do not restrict modification, rebuilding, reverse engineering for permitted purposes, or replacement of libraries as required by applicable licenses. Make build/install instructions available.
4. Check the SHA-256 asset, source link and release files before publishing the draft. Remove obsolete pre-license CI artifacts before changing repository visibility. Do not publish private settings or data.

This checklist is intentionally manual: a successful build or a generated manifest cannot certify legal compliance.
