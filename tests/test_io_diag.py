"""Diagnostic tracing is optional, local, and preserves storage semantics."""
import json
import os
import subprocess
import sys
import threading
from datetime import datetime
from uuid import UUID
from pathlib import Path

import pytest
from backup_desk import io_diag as diag
from backup_desk import engine, platform_io
from backup_desk.config import atomic_json, read_json


@pytest.fixture
def tracing(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    for key, value in [('_ENABLED', True), ('_failed', False), ('_stream', None), ('_size', 0), ('_active', 0), ('_files', [])]:
        monkeypatch.setattr(diag, key, value)
    yield tmp_path / 'local' / 'BackupDesk' / 'io-diagnostics'
    if diag._stream is not None:
        diag._stream.close()


def events(directory):
    files = list(directory.glob('io-*.jsonl'))
    assert len(files) == 1
    return [json.loads(line) for line in files[0].read_text(encoding='utf-8').splitlines()]


def test_disabled_creates_no_files(tmp_path):
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path), BACKUPDESK_IO_DIAG='0')
    subprocess.run([sys.executable, '-c', 'from backup_desk.io_diag import call; assert call("probe", "x", lambda: 7) == 7'], env=env, check=True)
    assert not (tmp_path / 'BackupDesk').exists()


def test_begin_visible_before_operation_completes(tracing):
    entered = threading.Event()
    release = threading.Event()
    def work():
        with diag.span('test.blocked', 'synthetic'):
            entered.set()
            assert release.wait(5)
    worker = threading.Thread(target=work, name='test-reader')
    worker.start()
    try:
        assert entered.wait(5)
        rows = events(tracing)
        assert len(rows) == 1 and rows[0]['event'] == 'begin'
        assert rows[0]['thread'] == 'test-reader'
    finally:
        release.set()
        worker.join(5)
    rows = events(tracing)
    assert [r['event'] for r in rows] == ['begin', 'end']
    assert rows[0]['id'] == rows[1]['id']
    assert rows[1]['outcome'] == 'ok'


def test_lock_and_json_are_traced_without_changing_content(tmp_path, tracing):
    root = tmp_path / 'synthetic-backup'
    root.mkdir()
    lock_path = root / 'lock'
    with engine.exclusive_project(lock_path) as f:
        lease = engine.Lease(f, lock_path)
        lease.check(force=True)
        atomic_json(root / 'durable.json', {'payload': 'PRIVATE_TEST_CONTENT'})
        atomic_json(root / 'status.json', {'payload': 'PRIVATE_TEST_CONTENT'}, durable=False)
        assert read_json(root / 'durable.json')['payload'] == 'PRIVATE_TEST_CONTENT'
        assert engine.read_telemetry(root / 'status.json')['payload'] == 'PRIVATE_TEST_CONTENT'
        with pytest.raises(engine.ProjectBusy):
            with engine.exclusive_project(lock_path):
                pass
    rows = events(tracing)
    ends = [r for r in rows if r['event'] == 'end']
    operations = {r['op'] for r in ends}
    assert {'lock.acquire', 'lock.lifetime', 'lock.validate', 'handle.write', 'handle.flush', 'handle.fsync', 'handle.close', 'json.publish', 'json.fsync', 'json.replace', 'json.read', 'telemetry.read'} <= operations
    assert len([r for r in ends if r['op']=='json.fsync']) == 1
    assert any(r['op']=='lock.acquire' and r['outcome']=='error' for r in ends)
    assert any(r['op']=='lock.validate' and r['path']==str(lock_path) for r in ends)
    assert 'PRIVATE_TEST_CONTENT' not in json.dumps(rows)
    assert {r['id'] for r in rows if r['event']=='begin'} == {r['id'] for r in ends}
    assert all(r['elapsed_ms']>=0 for r in ends)
    assert not list(root.glob('*.jsonl'))


def test_trace_failure_does_not_change_storage_error_or_return(tracing, monkeypatch):
    def fail():
        raise OSError('sink unavailable')
    monkeypatch.setattr(diag, '_local_directory', fail)
    assert diag.call('test', 'x', lambda: 42) == 42
    assert diag._failed
    exc = ValueError('original failure')
    def broken():
        raise exc
    with pytest.raises(ValueError) as caught:
        diag.call('test', 'x', broken)
    assert caught.value is exc


def test_error_event_keeps_original_exception(tracing):
    exc = OSError(22, 'original failure')
    with pytest.raises(OSError) as caught:
        with diag.span('test.failure', 'synthetic'):
            raise exc
    assert caught.value is exc
    row = events(tracing)[-1]
    assert row['outcome']=='error' and row['errno']==22


def test_observer_worker_has_engine_identity(tracing):
    from types import SimpleNamespace
    owner = SimpleNamespace(session='diagnostic-session', profile=SimpleNamespace(id='diagnostic-profile'))
    worker = threading.Thread(target=diag.observer_read(owner,'inventory','test-status',lambda: 7))
    worker.start(); worker.join(5)
    rows=events(tracing)
    assert len(rows)==2
    assert all(r['session']=='diagnostic-session' and r['profile']=='diagnostic-profile' for r in rows)


@pytest.mark.skipif(not platform_io.WINDOWS, reason='Native Win32 last-error semantics')
def test_native_failure_preserves_winerror(tracing):
    import ctypes
    def fake_native():
        ctypes.set_last_error(59)
        return 0
    assert diag.native_call('win.test','synthetic',fake_native,bool,())==0
    assert ctypes.get_last_error()==59
    row=events(tracing)[-1]
    assert row['outcome']=='error' and row['winerror']==59


class FrozenClock(datetime):
    @classmethod
    def now(cls, tz=None):
        fixed = datetime(2026, 12, 14, 12, 44, 21, 241976)
        return fixed if tz is None else fixed.astimezone(tz)


def test_trace_rotates_without_disabling_or_touching_other_sessions(tracing, monkeypatch):
    # Windows can return the same wall-clock timestamp for successive rotations.
    monkeypatch.setattr(diag, 'datetime', FrozenClock)
    monkeypatch.setattr(diag, '_MAX_BYTES', 1600)
    monkeypatch.setattr(diag, '_MAX_FILES', 3)
    tracing.mkdir(parents=True)
    unrelated = tracing / 'io-other-session.jsonl'
    unrelated.write_text('other session')
    for i in range(35):
        assert diag.call('test.rotation', str(i), lambda: i) == i
    assert not diag._failed
    assert unrelated.read_text() == 'other session'
    files = [p for p in tracing.glob('io-*.jsonl') if p != unrelated]
    assert len(files) == 3
    assert all(p.stat().st_size <= 1600 for p in files)
    rows = [json.loads(line) for p in files for line in p.read_text(encoding='utf-8').splitlines()]
    assert any(r['path'] == '34' and r['event'] == 'end' for r in rows)


def test_trace_retries_existing_segment_without_adopting_it(tracing, monkeypatch):
    monkeypatch.setattr(diag, 'datetime', FrozenClock)
    first, second = UUID(int=1), UUID(int=2)
    candidates = iter((first, second))
    monkeypatch.setattr(diag, 'uuid4', lambda: next(candidates))
    tracing.mkdir(parents=True)
    stamp = FrozenClock.now().strftime('%Y%m%d-%H%M%S-%f')
    existing = tracing / f'io-{stamp}-{os.getpid()}-{first.hex}.jsonl'
    existing.write_bytes(b'other session')
    assert diag.call('test.collision', 'synthetic', lambda: 7) == 7
    assert not diag._failed
    assert existing.read_bytes() == b'other session'
    assert len(diag._files) == 1 and diag._files[0] != existing
    rows = [json.loads(line) for line in diag._files[0].read_text(encoding='utf-8').splitlines()]
    assert [row['event'] for row in rows] == ['begin', 'end']
