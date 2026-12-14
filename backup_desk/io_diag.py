"""Opt-in local I/O tracing. No shared metadata, locks or protocol changes.

Each begin is written before the operation starts, so a hung syscall remains
visible. A failed trace sink disables tracing rather than failing backup I/O.
"""
from __future__ import annotations

import contextvars
import functools
import itertools
import inspect
import json
import logging
import os
import socket
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

LOG = logging.getLogger(__name__)
_ENABLED = os.environ.get('BACKUPDESK_IO_DIAG') == '1'
_MAX_BYTES = 16 * 1024 * 1024
_MAX_FILES = 4
_files = []
_guard = threading.Lock()
_ids = itertools.count(1)
_engine = contextvars.ContextVar('diag_engine', default=None)
_parent = contextvars.ContextVar('diag_parent', default=None)
_stream = None
_size = 0
_failed = False
_active = 0
_host = socket.gethostname()


def _local_directory():
    # Use LOCALAPPDATA of the isolated process. Never use a backup destination.
    raw = os.environ.get('LOCALAPPDATA')
    if not raw:
        raise OSError('LOCALAPPDATA must identify a local diagnostic directory')
    directory = (Path(raw) / 'BackupDesk' / 'io-diagnostics').resolve()
    if os.name == 'nt':
        import ctypes
        if not directory.drive or ctypes.windll.kernel32.GetDriveTypeW(directory.anchor) != 3:
            raise OSError('Diagnostic directory must be on a local fixed drive')
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _open_segment():
    """Create a fresh local segment under _guard, even on a coarse clock."""
    directory = _local_directory()
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    for _ in range(8):
        path = directory / f'io-{stamp}-{os.getpid()}-{uuid4().hex}.jsonl'
        try:
            stream = path.open('xb', buffering=0)
        except FileExistsError:
            # Never truncate or adopt a file from another diagnostic session.
            continue
        _files.append(path)
        return stream
    raise FileExistsError('Unable to allocate a unique diagnostic segment')


def _event(event, ident, operation, subject, parent, **extra):
    global _stream, _size, _failed, _active
    if _failed:
        return
    # Do not disturb ctypes' private Win32 last-error value, even if a caller
    # needs to inspect it immediately after an instrumented native call.
    if os.name == 'nt':
        import ctypes
        last_error = ctypes.get_last_error()
    try:
        with _guard:
            if _failed:
                return
            if _stream is None:
                _stream = _open_segment()
                _size = 0
            if event == 'begin':
                _active += 1
            else:
                _active -= 1
            engine = _engine.get()
            row = dict(ts=datetime.now().astimezone().isoformat(timespec='milliseconds'),
                       monotonic_ns=time.monotonic_ns(), event=event, id=ident,
                       parent=parent, op=operation, path=subject, host=_host,
                       pid=os.getpid(), thread=threading.current_thread().name,
                       tid=threading.get_ident(), active_spans=_active,
                       session=getattr(engine, 'session', None),
                       profile=getattr(getattr(engine, 'profile', None), 'id', None), **extra)
            data = (json.dumps(row, ensure_ascii=False, default=str) + '\n').encode('utf-8')
            if len(data) > _MAX_BYTES:
                raise OSError('Diagnostic event exceeds segment limit')
            if _size + len(data) > _MAX_BYTES:
                _stream.close(); _stream = None
                while len(_files) >= _MAX_FILES:
                    _files[0].unlink(missing_ok=True); _files.pop(0)
                _stream = _open_segment()
                _size = 0
            _stream.write(data)
            _size += len(data)
    except Exception:
        _failed = True
        try:
            LOG.warning('Diagnóstico E/S desactivado; el respaldo continúa', exc_info=True)
        except Exception:
            pass
    finally:
        if os.name == 'nt':
            ctypes.set_last_error(last_error)


@contextmanager
def span(operation, subject=None, **details):
    if not _ENABLED or _failed:
        yield
        return
    ident = next(_ids)
    parent = _parent.get()
    token = _parent.set(ident)
    _event('begin', ident, operation, subject, parent, **details)
    started = time.monotonic_ns()
    error = None
    native = {}
    try:
        yield native
    except BaseException as exc:
        error = exc
        raise
    finally:
        elapsed = (time.monotonic_ns() - started) / 1e6
        _event('end', ident, operation, subject, parent, elapsed_ms=elapsed,
               outcome='error' if error is not None or native.get('native_ok') is False else 'ok',
               error_type=type(error).__name__ if error is not None else None,
               errno=getattr(error, 'errno', None), winerror=getattr(error, 'winerror', native.get('native_winerror')), **details, **native)
        _parent.reset(token)


def call(operation, subject, fn, /, *args, **kwargs):
    if not _ENABLED or _failed:
        return fn(*args, **kwargs)
    with span(operation, subject):
        return fn(*args, **kwargs)


def native_call(operation, subject, fn, valid, args, **details):
    """Record native API return failures without changing last-error or raising."""
    if not _ENABLED or _failed:
        return fn(*args)
    import ctypes
    with span(operation, subject, **details) as result:
        value = fn(*args)
        last_error = ctypes.get_last_error()
        if result is not None:
            result['native_ok'] = bool(valid(value))
            if not result['native_ok']:
                result['native_winerror'] = last_error
    ctypes.set_last_error(last_error)
    return value


def traced(operation):
    """For ordinary functions whose first argument is a path."""
    def decorate(fn):
        first = next(iter(inspect.signature(fn).parameters))
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if not _ENABLED or _failed:
                return fn(*args, **kwargs)
            subject = args[0] if args else kwargs.get(first)
            return call(operation, str(subject), fn, *args, **kwargs)
        return wrapper
    return decorate


def engine_span(operation):
    def decorate(fn):
        @functools.wraps(fn)
        def wrapper(self, *args, **kwargs):
            if not _ENABLED or _failed:
                return fn(self, *args, **kwargs)
            token = _engine.set(self)
            try:
                with span(operation, str(self.store.dest)):
                    return fn(self, *args, **kwargs)
            finally:
                _engine.reset(token)
        return wrapper
    return decorate


def observer_read(engine, kind, path, read):
    if not _ENABLED or _failed:
        return read
    def wrapped():
        token = _engine.set(engine)
        try:
            with span('observer.' + kind, str(path)):
                return read()
        finally:
            _engine.reset(token)
    return wrapped
