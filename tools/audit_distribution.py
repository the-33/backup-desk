"""Audit the Windows payload; remove system runtimes and verify official Qt wheels.

The hashes authenticate the selected wheel files against the PyPI release listing,
not the full corresponding source or the legal status of the distribution.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_URL = 'https://aka.ms/vc14/vc_redist.x64.exe'
WHEELS = {
    'pyside6_essentials-6.12.1-cp310-abi3-win_amd64.whl': 'b5b31abbf2d5c64e8b756d81b198744ef62b0a3c47f0e33ca87523fdd369a9ea',
    'shiboken6-6.12.1-cp310-abi3-win_amd64.whl': '2f1946526681a6b18c5cb9bc3dd40c30d1eb1e074d5ae092ab05ecdd9b50b8ff',
}
VC_NAMES = frozenset(('msvcp140.dll','msvcp140_1.dll','msvcp140_2.dll','vcruntime140.dll','vcruntime140_1.dll'))


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def runtime_kind(name):
    name = name.lower()
    if name == 'ucrtbase.dll' or re.fullmatch(r'api-ms-win-(?:core|crt)-.+\.dll', name):
        return 'windows'
    if re.fullmatch(r'(?:msvcp|vcruntime|msvcr|concrt|vcomp)\d[^/]*\.dll', name):
        return 'vc'
    return None


def pe_version(path):
    import pefile
    pe = pefile.PE(str(path), fast_load=True)
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
        info = pe.VS_FIXEDFILEINFO[0]
        v = (info.FileVersionMS >> 16, info.FileVersionMS & 65535,
             info.FileVersionLS >> 16, info.FileVersionLS & 65535)
        if pe.FILE_HEADER.Machine != 0x8664 or v[0] != 14:
            raise ValueError(f'Unexpected runtime architecture/version: {path.name}: {v}')
        return v
    finally:
        pe.close()


def remove_system_runtimes(root):
    removed = []
    required = {}
    targets = []
    for path in sorted(root.rglob('*')):
        if not path.is_file() or path.suffix.lower() != '.dll':
            continue
        name = path.name.lower()
        kind = runtime_kind(name)
        if not kind:
            continue
        record = {'path': path.relative_to(root).as_posix(), 'sha256': digest(path), 'kind': kind}
        if kind == 'vc':
            if name not in VC_NAMES:
                raise ValueError(f'Unreviewed Visual C++ library: {name}')
            version = pe_version(path)
            required[name] = max(required.get(name, (0,0,0,0)), version)
            record['version'] = '.'.join(map(str,version))
        removed.append(record)
        targets.append(path)
    if set(required) != VC_NAMES:
        raise ValueError(f'Unexpected VC runtime set: {sorted(required)}')
    # No mutation until the entire runtime set has been inspected.
    for path in targets:
        path.unlink()
    data = {'windows': 'Windows 10/11 x64', 'vc_redist_url': RUNTIME_URL,
            'required_files': {n: '.'.join(map(str,v)) for n,v in sorted(required.items())},
            'removed_files': removed}
    (root/'RUNTIME-REQUIREMENTS.json').write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    shutil.copy2(ROOT/'installer/check-runtime.ps1', root/'check-runtime.ps1')
    return data


def verify_wheels(root, wheel_dir):
    index = {}
    wheels = []
    for name, expected in WHEELS.items():
        path = wheel_dir/name
        if digest(path) != expected:
            raise ValueError(f'Official wheel checksum mismatch: {name}')
        wheels.append({'filename': name, 'sha256': expected,
                       'pypi': 'https://pypi.org/project/' + ('shiboken6' if name.startswith('shiboken') else 'PySide6-Essentials') + '/6.12.1/',
                       'qt_checksum': 'https://download.qt.io/official_releases/QtForPython/' + ('shiboken6' if name.startswith('shiboken') else 'pyside6-essentials') + '/' + name + '.mirrorlist'})
        with zipfile.ZipFile(path) as z:
            for entry in z.namelist():
                p = PurePosixPath(entry)
                if p.suffix.lower() not in ('.dll','.pyd'):
                    continue
                key = (p.name.lower(), hashlib.sha256(z.read(entry)).hexdigest())
                index.setdefault(key, []).append({'wheel':name,'member':entry})
    matches = []
    for p in sorted(root.rglob('*')):
        if not p.is_file() or p.suffix.lower() not in ('.dll','.pyd','.exe'):
            continue
        if runtime_kind(p.name):
            raise ValueError(f'System runtime remains bundled: {p}')
        rel = p.relative_to(root).as_posix()
        if not rel.lower().startswith(('_internal/pyside6/','_internal/shiboken6/')):
            continue
        sha = digest(p)
        origins = index.get((p.name.lower(),sha))
        if not origins:
            raise ValueError(f'Unmatched Qt native file: {rel}')
        matches.append({'path':rel,'sha256':sha,'origins':origins})
    if not matches:
        raise ValueError('No Qt native files found')
    data={'wheels':wheels,'matched_native_files':matches}
    (root/'WHEEL-PROVENANCE.json').write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    return data


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('wheels',type=Path)
    args=parser.parse_args()
    runtime=remove_system_runtimes(args.output)
    evidence=verify_wheels(args.output,args.wheels)
    print(f"Removed {len(runtime['removed_files'])} system runtime files; verified {len(evidence['matched_native_files'])} Qt binaries")
