"""Generate distribution notices from the exact environment used for the build."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import json
from pathlib import Path
import platform
import ssl
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]


def source_links(qt: str, pyside: str, python: str, pyinstaller: str) -> dict[str, str]:
    for value in (qt, pyside, python, pyinstaller):
        if not re.fullmatch(r'\d+\.\d+\.\d+', value):
            raise ValueError(f'Unsupported source version: {value}')
    minor = '.'.join(qt.split('.')[:2])
    return {
        'Qt': f'https://download.qt.io/official_releases/qt/{minor}/{qt}/single/qt-everywhere-src-{qt}.tar.xz',
        'PySide6 and Shiboken6': f'https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{pyside}-src/pyside-setup-everywhere-src-{pyside}.tar.xz',
        'CPython': f'https://www.python.org/ftp/python/{python}/Python-{python}.tgz',
        'PyInstaller': f'https://github.com/pyinstaller/pyinstaller/archive/refs/tags/v{pyinstaller}.tar.gz',
    }


def notice_file(path: Path) -> bool:
    parts = [p.lower() for p in path.parts]
    name = path.name.lower()
    return (path.suffix.lower() not in {'.py', '.pyc', '.pyo', '.dll', '.pyd', '.exe'} and ('licenses' in parts or 'licences' in parts or
            name.startswith(('license', 'licence', 'copying', 'copyright', 'notice', 'third_party', 'third-party'))))


def check_openssl_versions(output: Path, expected: str):
    """Fail rather than silently ship a second undocumented crypto runtime."""
    found=[]
    for p in sorted(output.rglob('*.dll')):
        if not p.name.lower().startswith('libcrypto-3'): continue
        versions={v.decode('ascii') for v in re.findall(rb'OpenSSL (3\.\d+\.\d+)\b',p.read_bytes())}
        if versions!={expected}:
            raise RuntimeError(f'Undocumented OpenSSL runtime {p.name}: {sorted(versions)}; expected {expected}')
        found.append({'path':p.relative_to(output).as_posix(),'version':expected})
    if not found: raise RuntimeError('No CPython OpenSSL 3 crypto runtime found')
    return found


def collect(output: Path, repo: str, commit: str, upstream_notices=False) -> None:
    from PySide6 import __version__ as pyside
    from PySide6.QtCore import qVersion
    import shiboken6
    qt = qVersion()
    python = platform.python_version()
    installer = md.version('pyinstaller')
    if shiboken6.__version__ != pyside:
        raise ValueError('PySide6 and Shiboken6 versions differ; review source mapping')
    links = source_links(qt, pyside, python, installer)
    if md.version('pathspec') != '1.1.1':
        raise ValueError('Unreviewed pathspec version')
    links['pathspec (MPL-2.0)'] = 'https://pypi.org/project/pathspec/1.1.1/#files'
    if repo and not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise ValueError('Invalid repository')
    if commit and not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Invalid commit')
    output = output.resolve()
    notices = output / 'licenses'
    notices.mkdir(exist_ok=True)
    for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md'):
        shutil.copy2(ROOT / name, output / name)
    shutil.copy2(ROOT / 'licenses' / 'LGPL-3.0.txt', notices / 'LGPL-3.0.txt')
    packages = {}
    for dist in sorted(md.distributions(), key=lambda d: d.metadata.get('Name', '').lower()):
        name = dist.metadata.get('Name', '')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', name):
            continue
        files = []
        for entry in dist.files or []:
            rel = Path(str(entry))
            if rel.is_absolute() or '..' in rel.parts or not notice_file(rel):
                continue
            src = Path(dist.locate_file(entry))
            if not src.is_file():
                continue
            dst = notices / name / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            files.append(dst.relative_to(output).as_posix())
        packages[name] = {'version': dist.version, 'license_expression': dist.metadata.get('License-Expression'), 'notice_files': sorted(files)}
    python_notices = []
    for name in ('LICENSE.txt', 'LICENSE', 'LICENSE.rst'):
        src = Path(sys.base_prefix) / name
        if src.is_file():
            dst = notices / ('CPython-' + name)
            shutil.copy2(src, dst)
            python_notices.append(dst.relative_to(output).as_posix())
    upstream = {}
    if upstream_notices:
        from upstream_notices import collect as collect_upstream
        upstream = collect_upstream(output, qt, python)
        links['OpenSSL (CPython runtime)'] = upstream['OpenSSL (CPython runtime)']['source']
    crypto = check_openssl_versions(output,ssl.OPENSSL_VERSION.split()[1]) if sys.platform=='win32' else []
    binaries = []
    for p in sorted(output.rglob('*')):
        if p.is_file() and p.suffix.lower() in {'.dll', '.pyd', '.exe'}:
            with p.open('rb') as f:
                digest = hashlib.file_digest(f, 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else hashlib.sha256(f.read()).hexdigest()
            binaries.append({'path': p.relative_to(output).as_posix(), 'sha256': digest})
    report = {'repository': repo, 'commit': commit, 'python': python, 'qt': qt, 'pyside6': pyside,
              'shiboken6': shiboken6.__version__, 'pyinstaller': installer, 'upstream_source': links,
              'upstream_notices': upstream, 'python_notice_files': python_notices, 'build_environment': packages, 'native_binaries': binaries, 'openssl_runtime_files': crypto}
    for filename, key in (('RUNTIME-REQUIREMENTS.json','external_runtime'), ('WHEEL-PROVENANCE.json','wheel_provenance')):
        report[key] = json.loads((output/filename).read_text(encoding='utf-8'))
    shutil.copy2(ROOT/'docs/distribution/CORRESPONDING_SOURCE.md',output/'CORRESPONDING_SOURCE.md')
    shutil.copy2(ROOT/'docs/distribution/LICENSE_COMPLIANCE.md',output/'LICENSE_COMPLIANCE.md')
    (output / 'BUILD-DEPENDENCIES.json').write_text(json.dumps(report, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    own = f'https://github.com/{repo}/archive/{commit}.zip' if repo and commit else 'The source checkout used for this local build.'
    lines = ['# Corresponding source and build provenance', '', 'Backup Desk (GPL-3.0-only): ' + own, '',
             'The following upstream source archives correspond to the reported upstream release versions.',
             'Review wheel build patches/configuration and all bundled components before public distribution.', '']
    lines += [f'- {name}: {url}' for name, url in links.items()]
    lines += ['', 'Build scripts and tests are included in the Backup Desk source checkout.',
              'BUILD-DEPENDENCIES.json lists the complete build environment (not all packages are redistributed),',
              'bundled native file hashes, and collected license file locations.',
              'See THIRD_PARTY_NOTICES.md, CORRESPONDING_SOURCE.md and LICENSE_COMPLIANCE.md for notices, build instructions and remaining review.',
              'WHEEL-PROVENANCE.json identifies the exact SHA-256 pinned official Windows x64 wheels and every retained Qt native file.',
              'Windows 10/11 x64 system UCRT and a sufficiently recent Microsoft Visual C++ x64 runtime are required. No copies of these DLLs are distributed. See RUNTIME-REQUIREMENTS.json for the minimum per-file versions.',
              'Official Microsoft runtime download: https://aka.ms/vc14/vc_redist.x64.exe',
              'The setup and current updater download the signed official runtime only if required. The Windows CLR launcher also supports legacy updaters: when the runtime is missing, it requests prerequisite installation separately and returns a startup failure so the old updater can roll back and retry. A UAC prompt or restart may be required. No forced restart.',
              '']
    (output / 'SOURCE.md').write_text('\n'.join(lines), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--repo', default='')
    parser.add_argument('--commit', default='')
    parser.add_argument('--upstream-notices', action='store_true')
    args = parser.parse_args()
    collect(args.output, args.repo, args.commit, args.upstream_notices)
