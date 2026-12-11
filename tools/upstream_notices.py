"""Collect upstream license and attribution files from versioned sources.

This is evidence for manual distribution review, not a compliance certificate.
Only regular notice files are copied; source archives themselves are linked.
"""
from pathlib import Path, PurePosixPath
import json
import re
import ssl
import tarfile
import urllib.request


def is_notice(path):
    p = PurePosixPath(path)
    name = p.name.lower()
    return (p.suffix.lower() not in {'.py', '.pyc', '.cpp', '.h', '.c', '.qml', '.js'}
            and (name.startswith(('license', 'licence', 'copying', 'copyright', 'notice', 'authors'))
                 or name == 'qt_attribution.json' or name.endswith(('.license', '.copyright'))
                 or 'licenses' in [part.lower() for part in p.parts]))


def fetch(url, dest):
    req = urllib.request.Request(url, headers={'User-Agent': 'BackupDesk-license-collector/1.0'})
    with urllib.request.urlopen(req, timeout=90) as r:
        data = r.read(8 * 1024 * 1024 + 1)
    if len(data) > 8 * 1024 * 1024 or not data:
        raise ValueError(f'Unexpected notice length: {url}')
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)


def collect_qt_module(module, version, destination):
    url = f'https://codeload.github.com/qt/{module}/tar.gz/refs/tags/v{version}'
    req = urllib.request.Request(url, headers={'User-Agent': 'BackupDesk-license-collector/1.0'})
    saved = 0
    with urllib.request.urlopen(req, timeout=120) as r, tarfile.open(fileobj=r, mode='r|gz') as archive:
        for item in archive:
            path = PurePosixPath(item.name)
            if not item.isfile() or path.is_absolute() or '..' in path.parts or len(path.parts) < 2:
                continue
            rel = PurePosixPath(*path.parts[1:])
            if not is_notice(rel) or item.size > 8 * 1024 * 1024:
                continue
            target = destination.joinpath(*rel.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(item) as f:
                target.write_bytes(f.read())
            saved += 1
    if not saved:
        raise RuntimeError(f'No notices found for {module} {version}')
    return {'source': url, 'notice_count': saved}


def collect(output, qt, python):
    root = output / 'licenses' / 'upstream'
    result = {}
    for module in ('qtbase', 'qtsvg', 'qtimageformats'):
        result[module] = collect_qt_module(module, qt, root / module)
    openssl = ssl.OPENSSL_VERSION.split()[1]
    if not re.fullmatch(r'3\.\d+\.\d+', openssl):
        raise RuntimeError(f'Unreviewed OpenSSL version: {openssl}')
    url = f'https://raw.githubusercontent.com/openssl/openssl/openssl-{openssl}/LICENSE.txt'
    fetch(url, root / 'OpenSSL' / 'LICENSE.txt')
    result['OpenSSL (CPython runtime)'] = {'version': openssl, 'source': f'https://github.com/openssl/openssl/archive/refs/tags/openssl-{openssl}.tar.gz', 'license': url}
    for name in ('LICENSE', 'Doc/license.rst', 'PC/crtlicense.txt', 'PCbuild/get_externals.bat'):
        url = f'https://raw.githubusercontent.com/python/cpython/v{python}/{name}'
        fetch(url, root / 'CPython' / name)
    result['CPython additional notices'] = {'version': python, 'source': f'https://github.com/python/cpython/tree/v{python}'}
    (root / 'NOTICE-SOURCES.json').write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    return result
