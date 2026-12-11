"""Copy local state once, with both application locks held by the caller.

The legacy installation stays untouched for manual recovery. Never merge
independently edited state or copy installed binaries, staging, or locks.
"""
from pathlib import Path
import os
import uuid
from .config import atomic_json, read_json

STATE_FILES = ('settings.json', 'client.json', 'theme.json', 'layout.ini',
               'updates.json', 'notifications.json', 'backup.log',
               'backup.log.1', 'backup.log.2', 'backup.log.3', 'update.log')
MARKER = 'migration-v1.json'


def migrate_local(legacy: Path, dest: Path):
    marker = dest / MARKER
    if marker.exists():
        if read_json(marker) != {'schema': 1}:
            raise ValueError('Registro de migración no válido')
        return False
    if not legacy.is_dir():
        return False
    dest.mkdir(parents=True, exist_ok=True)
    files = []
    for name in STATE_FILES:
        src, dst = legacy / name, dest / name
        if not src.exists():
            continue
        if not src.is_file() or src.is_symlink():
            raise ValueError(f'Archivo de configuración antiguo no válido: {name}')
        data = src.read_bytes()
        if dst.exists() and (not dst.is_file() or dst.read_bytes() != data):
            raise ValueError(f'Configuración local duplicada: {name}. No se sobrescribirá.')
        files.append((dst, data))
    # Preflight all conflicts before modifying anything. A partially completed
    # migration can be retried if the copied files are byte-identical.
    for dst, data in files:
        if dst.exists():
            continue
        tmp = dst.with_name(dst.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            with tmp.open('xb') as f:
                f.write(data); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, dst)
        finally:
            tmp.unlink(missing_ok=True)
    atomic_json(marker, {'schema': 1})
    return True
