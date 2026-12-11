"""Fetch pinned Qt release source archives; attach them only to draft releases."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

# Publisher SHA-256 values independently checked for release 1.4.4.
# Update explicitly when upgrading the corresponding dependency.
PINS = {
    '6.12.1': {
        'Qt': ('qt-everywhere-src-6.12.1.tar.xz',
               'https://download.qt.io/official_releases/qt/6.12/6.12.1/single/qt-everywhere-src-6.12.1.tar.xz',
               'cedb7a6dd4aec5d1c9d03df46028a523c9a274869528a6f3041667f47d14966f'),
        'PySide6 and Shiboken6': ('pyside-setup-everywhere-src-6.12.1.tar.xz',
               'https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/pyside-setup-everywhere-src-6.12.1.tar.xz',
               '0aa1cc6fccad1a3d326c01a793597d2c7cc9c81a9da2c2dd37e5d0bab04f2300'),
    },
}


def selected_sources(manifest):
    qt, pyside, shiboken = (manifest[k] for k in ('qt', 'pyside6', 'shiboken6'))
    if shiboken != pyside:
        raise ValueError('PySide6/Shiboken6 version mismatch')
    sources = []
    for key, version in (('Qt', qt), ('PySide6 and Shiboken6', pyside)):
        try:
            name, url, digest = PINS[version][key]
        except KeyError as exc:
            raise ValueError(f'No approved source pin for {key} {version}') from exc
        if manifest['upstream_source'][key] != url:
            raise ValueError(f'Manifest source URL differs from approved pin: {key}')
        sources.append((name, url, digest))
    return sources


def verify(path: Path, expected: str):
    with path.open('rb') as f:
        actual = hashlib.file_digest(f, 'sha256').hexdigest()
    if actual != expected:
        raise ValueError(f'SHA256 mismatch: {path.name}: {actual} != {expected}')
    print(f'SHA256 verified: {path.name}', flush=True)


def fetch(output: Path, source):
    name, url, digest = source
    output.mkdir(parents=True, exist_ok=True)
    path = output / name
    if path.exists():
        verify(path, digest)
        return path
    partial = path.with_suffix(path.suffix + '.part')
    try:
        subprocess.run(['curl', '--fail', '--location', '--retry', '3',
                        '--connect-timeout', '30', '--max-time', '900',
                        '--proto', '=https', '--proto-redir', '=https',
                        '--output', str(partial), url], check=True)
        verify(partial, digest)
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    return path


def gh(*args, capture=False):
    return subprocess.run(['gh', *args], check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def read_manifest(path: Path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def draft_info(repo, tag):
    info = json.loads(gh('release', 'view', tag, '--repo', repo,
                         '--json', 'isDraft,tagName,assets', capture=True))
    if info['isDraft'] is not True or info['tagName'] != tag:
        raise ValueError('Refusing to modify a published or mismatched release')
    return info


def attach(repo, tag, output: Path):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise ValueError('Invalid repository')
    if not re.fullmatch(r'v\d+\.\d+\.\d+', tag):
        raise ValueError('Invalid release tag')
    info = draft_info(repo, tag)
    names = {asset['name'] for asset in info['assets']}
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        work = Path(temp)
        manifest_path = work / 'BackupDesk-build-dependencies.json'
        gh('release', 'download', tag, '--repo', repo, '--pattern', manifest_path.name,
           '--dir', str(work))
        manifest = read_manifest(manifest_path)
        commit = gh('api', f'repos/{repo}/commits/{tag}', '--jq', '.sha', capture=True).strip()
        if manifest['repository'].casefold() != repo.casefold() or manifest['commit'] != commit:
            raise ValueError('Release manifest does not match repository/tag commit')
        sources = selected_sources(manifest)
        pending = []
        for source in sources:
            name, _, digest = source
            if name in names:
                gh('release', 'download', tag, '--repo', repo, '--pattern', name,
                   '--dir', str(work))
                verify(work / name, digest)
            else:
                pending.append(fetch(work, source))
        # Never overwrite existing assets. Recheck draft state before upload.
        if pending:
            draft_info(repo, tag)
            gh('release', 'upload', tag, '--repo', repo, *(str(p) for p in pending))
        final = draft_info(repo, tag)
        final_names = {a['name'] for a in final['assets']}
        if not {s[0] for s in sources} <= final_names:
            raise ValueError('Missing source assets after upload')
        print(f'{tag}: both pinned Qt source archives are attached')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    prepare = sub.add_parser('prepare')
    prepare.add_argument('--manifest', type=Path, required=True)
    prepare.add_argument('--output', type=Path, required=True)
    backfill = sub.add_parser('attach')
    backfill.add_argument('--repo', required=True)
    backfill.add_argument('--tag', required=True)
    backfill.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'prepare':
        for source in selected_sources(read_manifest(args.manifest)):
            fetch(args.output, source)
    else:
        attach(args.repo, args.tag, args.output)


if __name__ == '__main__':
    main()
