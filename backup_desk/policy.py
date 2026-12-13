"""Shared, versioned project policy. Rule blobs are immutable and addressed by SHA-256.

The project marker is the atomic commit point. Older clients compare schema-1
markers exactly and refuse to write when a project has opted into schema 2.
The policy revision invalidates stale decisions across policy changes.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import os
import uuid
from . import platform_io as io
from .config import atomic_json, read_json
from .ignore_rules import compile_backup, MAX_RULE_BYTES


@dataclass(frozen=True)
class Policy:
    modified: str = 'keep_both'
    deleted: str = 'ask'
    detect_moves: bool = True
    respect_gitignore: bool = False
    bckignore: str = ''

    def validate(self):
        if self.modified not in ('keep_both','replace','ask') or self.deleted not in ('ask','keep','delete'):
            raise ValueError('Política de respaldo no válida')
        if type(self.detect_moves) is not bool or type(self.respect_gitignore) is not bool:
            raise ValueError('Opciones de respaldo no válidas')
        compile_backup(self.bckignore)
        return self


def identity_matches(identity, marker):
    if not isinstance(marker,dict):
        return False
    if marker.get('schema') == 1:
        return marker == identity
    if marker.get('schema') != 2 or set(marker) != set(identity) | {'policy'}:
        return False
    return {k:(1 if k=='schema' else marker[k]) for k in identity} == identity


def _rule_path(meta, digest):
    if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('Identificador .bckignore inválido')
    return meta/'rules'/digest/'.bckignore'


def _read_blob(path, sha):
    io.check_components(path)
    with io.stable_reader(path) as f:
        data=f.read(MAX_RULE_BYTES+1)
    if len(data)>MAX_RULE_BYTES or hashlib.sha256(data).hexdigest()!=sha:
        raise ValueError('El contenido de .bckignore no coincide con la política compartida')
    return data.decode('utf-8')


def load_policy(meta, marker, identity):
    if not identity_matches(identity,marker):
        raise ValueError('El destino ya está asociado a otro disco/carpeta o protocolo incompatible')
    if marker['schema']==1:
        return Policy()
    p=marker['policy']
    fields={'modified','deleted','detect_moves','respect_gitignore','rules_sha256'}
    if not isinstance(p,dict) or set(p) not in (fields,fields|{'revision'}):
        raise ValueError('Política compartida incompatible')
    policy_revision(marker)
    sha=p['rules_sha256']
    return Policy(p['modified'],p['deleted'],p['detect_moves'],p['respect_gitignore'],_read_blob(_rule_path(meta,sha),sha)).validate()


def policy_revision(marker):
    value=marker.get('policy',{}).get('revision','legacy')
    if value!='legacy' and (not isinstance(value,str) or len(value)!=32 or any(c not in '0123456789abcdef' for c in value)):
        raise ValueError('Revisión de política inválida')
    return value


def save_policy(meta, identity, policy, check, expected, *, expected_revision=None, new_revision=None):
    """Caller holds the exclusive project lease and passes a forced lease check.

    Compare-and-swap prevents editing an outdated policy. A failed commit leaves
    only an unused immutable rule blob, never an inconsistent active policy.
    """
    policy.validate(); check()
    marker_path=meta/'project.json'; io.check_components(marker_path)
    current=read_json(marker_path)
    if load_policy(meta,current,identity)!=expected or (expected_revision is not None and policy_revision(current)!=expected_revision):
        raise ValueError('La política ha cambiado en otro equipo; vuelve a abrirla')
    for pending in (meta/'moves'/'pending.json',meta/'operations'/'pending.json'):
        io.check_components(pending)
        if pending.exists(): raise ValueError('Hay una operación pendiente de recuperar')
    if new_revision is not None and (not isinstance(new_revision,str) or len(new_revision)!=32 or any(c not in '0123456789abcdef' for c in new_revision)):
        raise ValueError('Nueva revisión de política no válida')
    revision=policy_revision(current) if policy==expected else (new_revision or uuid.uuid4().hex)
    data=policy.bckignore.encode('utf-8'); sha=hashlib.sha256(data).hexdigest(); path=_rule_path(meta,sha)
    io.check_components(path); path.parent.mkdir(parents=True,exist_ok=True); io.check_components(path)
    try:
        _read_blob(path,sha)
    except FileNotFoundError:
        tmp=path.with_name('.bckignore.'+uuid.uuid4().hex+'.tmp')
        created=False
        try:
            with io.close_preserving_error(tmp.open('xb')) as f:
                created=True; f.write(data); f.flush(); os.fsync(f.fileno())
            check(); io.check_components(path); io.publish_no_replace(tmp,path)
        finally:
            if created:
                try: tmp.unlink(missing_ok=True)
                except OSError: pass
    _read_blob(path,sha)
    payload={'modified':policy.modified,'deleted':policy.deleted,'detect_moves':policy.detect_moves,'respect_gitignore':policy.respect_gitignore,'rules_sha256':sha,'revision':revision}
    check(); atomic_json(marker_path,{**identity,'schema':2,'policy':payload},before_replace=check)
