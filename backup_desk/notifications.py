"""Local completion notification deduplication (never changes backup metadata)."""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from .config import atomic_json, read_json

LOG = logging.getLogger(__name__)


def profile_key(profile):
    """Keep a profile's history across restarts, but not a reassigned destination."""
    identity = [profile.id, str(profile.destination).casefold(), profile.identity]
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


class CompletionNotifications:
    def __init__(self, path: Path):
        self.path = path
        self.profiles = {}
        try:
            data = read_json(path, {})
            if isinstance(data, dict) and data.get('schema') == 1:
                profiles = data.get('profiles', {})
                if isinstance(profiles, dict):
                    self.profiles = {k: v for k, v in profiles.items() if isinstance(v, dict)}
        except (OSError, ValueError, TypeError):
            LOG.warning('No se pudo leer el historial de notificaciones', exc_info=True)

    def observe(self, key: str, snapshot: dict) -> bool:
        """True once per genuinely new/changed verified material, at local completion.

        Scan phases, timestamps, audit passes, removed sources and stale/remote
        observations are not notification events. A first nonempty completion
        seeds the history, including when upgrading an existing installation.
        """
        if (snapshot.get('phase') != 'Al día' or snapshot.get('stale') or
                snapshot.get('shared') or snapshot.get('remote_active') or
                snapshot.get('nas_online') is not True or snapshot.get('errors') or
                not snapshot.get('files', 0) or snapshot.get('complete') != snapshot.get('files')):
            return False
        records = {}
        for record in snapshot.get('backups', []):
            if not isinstance(record, dict):
                continue
            rel, sha = record.get('rel'), record.get('sha256')
            if (isinstance(rel, str) and rel and isinstance(sha, str) and
                    len(sha) == 64 and all(c in '0123456789abcdef' for c in sha.lower())):
                records[rel.casefold()] = sha.lower()
        if not records:
            return False
        previous = self.profiles.get(key, {})
        if not any(previous.get(rel) != sha for rel, sha in records.items()):
            return False
        # Remember removed paths as well: removing/reconnecting the same source
        # must not turn a routine scan into another completion notification.
        self.profiles[key] = {**previous, **records}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_json(self.path, {'schema': 1, 'profiles': self.profiles})
        except OSError:
            # Still deduplicate in memory if local storage is unavailable.
            LOG.warning('No se pudo guardar el historial de notificaciones', exc_info=True)
        return True
