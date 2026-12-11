import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import qt_release_sources as sources


def manifest():
    return {'repository': 'owner/repo', 'commit': 'a' * 40,
            'qt': '6.12.1', 'pyside6': '6.12.1', 'shiboken6': '6.12.1',
            'upstream_source': {key: pin[1] for key, pin in sources.PINS['6.12.1'].items()}}


def test_manifest_pins():
    assert len(sources.selected_sources(manifest())) == 2
    for field in ('qt', 'pyside6', 'shiboken6'):
        m = manifest(); m[field] = '6.99.1'
        with pytest.raises(ValueError):
            sources.selected_sources(m)
    m = manifest(); m['upstream_source']['Qt'] = 'https://example.com/other'
    with pytest.raises(ValueError):
        sources.selected_sources(m)


def test_fetch_verified_and_corrupt(tmp_path, monkeypatch):
    payload = b'test payload'
    digest = hashlib.sha256(payload).hexdigest()
    source = ('test.tar.xz', 'https://example.com/test', digest)
    def curl(args, **kwargs):
        Path(args[args.index('--output') + 1]).write_bytes(payload)
    monkeypatch.setattr(sources.subprocess, 'run', curl)
    path = sources.fetch(tmp_path, source)
    assert path.read_bytes() == payload
    assert sources.fetch(tmp_path, source) == path
    path.write_bytes(b'wrong')
    with pytest.raises(ValueError):
        sources.fetch(tmp_path, source)
    path.unlink()
    with pytest.raises(ValueError):
        sources.fetch(tmp_path, (source[0], source[1], '0' * 64))
    assert not path.exists()
    assert not list(tmp_path.glob('*.part'))


def test_published_release_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'gh', lambda *args, **kwargs: json.dumps({'isDraft': False, 'tagName': 'v1.4.5', 'assets': []}))
    with pytest.raises(ValueError, match='published'):
        sources.attach('owner/repo', 'v1.4.5', tmp_path)


def test_attach_missing_and_existing(tmp_path, monkeypatch):
    data = b'valid archive'
    digest = hashlib.sha256(data).hexdigest()
    pins = [('one.tar.xz', 'https://example.com/one', digest), ('two.tar.xz', 'https://example.com/two', digest)]
    monkeypatch.setattr(sources, 'selected_sources', lambda m: pins)
    names = {'one.tar.xz', 'BackupDesk-build-dependencies.json'}
    uploads = []
    def fake_gh(*args, **kwargs):
        if args[:2] == ('release', 'view'):
            return json.dumps({'isDraft': True, 'tagName': 'v1.4.5', 'assets': [{'name': n} for n in names]})
        if args[:2] == ('release', 'download'):
            name = args[args.index('--pattern')+1]
            path = Path(args[args.index('--dir')+1]) / name
            path.write_bytes(json.dumps(manifest()).encode() if name.endswith('.json') else data)
            return
        if args[0] == 'api':
            return 'a' * 40
        if args[:2] == ('release', 'upload'):
            for path in args[5:]:
                p = Path(path); assert p.read_bytes() == data
                names.add(p.name); uploads.append(p.name)
            return
        raise AssertionError(args)
    def fake_fetch(out, source):
        path = out / source[0]; path.write_bytes(data); return path
    monkeypatch.setattr(sources, 'gh', fake_gh)
    monkeypatch.setattr(sources, 'fetch', fake_fetch)
    sources.attach('owner/repo', 'v1.4.5', tmp_path)
    assert uploads == ['two.tar.xz']
    sources.attach('owner/repo', 'v1.4.5', tmp_path)
    assert uploads == ['two.tar.xz']
