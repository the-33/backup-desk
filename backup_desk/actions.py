"""Policy decisions and restartable mutations of verified backup records.

Only the writer with the actual source and exclusive lease may execute a decision.
A pending transaction is completed before scanning or allowing new policy actions.
"""
from __future__ import annotations
from dataclasses import asdict
import hashlib, json, os, time, uuid
from pathlib import Path
from . import platform_io as io
from .config import atomic_json, read_json
from .moves import MoveExecutor, MoveBlocked, relative_path, sync_dir
from .policy import load_policy, save_policy, policy_revision
from .reconciliation import valid_hash, record_size


def token_for(kind, rel, record, source, policy, revision="legacy"):
    payload=[kind,rel,record,source,asdict(policy),revision]
    return hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def allowed(kind):
    return ('keep','delete') if kind=='deleted' else ('keep','keep_both','replace') if kind=='modified' else ()


def decision_path(store, rel):
    from .engine import key
    relative_path(rel)
    return store.meta/'decisions'/(key(rel)+'.json')


def submit_decision(store, identity, row, action, check):
    """Called under exclusive lease by an eventual UI/CLI controller.

    This records intent only. Writer independently derives and matches token.
    An old snapshot cannot authorize a different file or policy.
    """
    from .engine import ensure_dir
    if not row.get('editable') or action not in allowed(row.get('kind')) or not valid_hash(row.get('token')):
        raise ValueError('Decisión no válida')
    check(); marker=read_json(store.meta/'project.json'); policy=load_policy(store.meta,marker,identity)
    if row.get('revision')!=policy_revision(marker): raise ValueError('La política ha cambiado; actualiza el inventario')
    if getattr(policy,row['kind'])!='ask': raise ValueError('La política ya no permite decisiones manuales')
    if marker['schema']==1 or 'revision' not in marker.get('policy',{}): save_policy(store.meta,identity,policy,check,expected=policy)
    path=decision_path(store,row['rel']); ensure_dir(path.parent); io.check_components(path)
    atomic_json(path,{'schema':1,'rel':row['rel'],'kind':row['kind'],'token':row['token'],'action':action},before_replace=check); sync_dir(path.parent)


class ActionExecutor(MoveExecutor):
    def __init__(self,engine):
        super().__init__(engine); self.root=self.store.meta/'operations'; self.pending=self.root/'pending.json'
    def decision(self,kind,rel,record,source):
        policy=self.engine.policy; configured=getattr(policy,kind)
        tok=token_for(kind,rel,record,source,policy,self.engine.policy_revision)
        manual=configured=='ask'; action='pending' if manual else configured
        if manual:
            path=decision_path(self.store,rel); io.check_components(path); d=read_json(path,{})
            if isinstance(d,dict) and d.get('schema')==1 and d.get('rel')==rel and d.get('kind')==kind and d.get('token')==tok and d.get('action') in allowed(kind): action=d['action']
        return {'rel':rel,'kind':kind,'token':tok,'revision':self.engine.policy_revision,'editable':manual,'action':action,'source':source,'size':source[0] if source else record_size(record or {}),'mtime':source[1] if source else (record or {}).get('source',[None,None])[1] if record_size(record or {}) is not None else None,'state':'pending' if action=='pending' else 'automatic' if not manual else 'requested'}
    def upgrade(self):
        self.check(); marker=read_json(self.store.meta/'project.json')
        if policy_revision(marker)!=self.engine.policy_revision: raise MoveBlocked('Política modificada')
        if marker['schema']==1 or 'revision' not in marker.get('policy',{}): save_policy(self.store.meta,self.engine.profile.identity,self.engine.policy,self.check,expected=self.engine.policy)
        elif load_policy(self.store.meta,marker,self.engine.profile.identity)!=self.engine.policy: raise MoveBlocked('Política modificada')
    def hash_file(self,p):
        from .engine import digest,signature
        io.check_components(p)
        with io.stable_reader(p) as f:
            before=signature(os.fstat(f.fileno())); sha,n=digest(f,self.engine.check,block=self.engine.block)
            if n!=before[0] or signature(os.fstat(f.fileno()))!=before: raise MoveBlocked('Archivo cambiado durante comprobación')
        return sha,before[0]
    def source_absent(self,rel):
        root=self.engine.source
        resolved=self.engine.profile.resolve(self.engine.required_hardware) if self.engine.required_hardware else self.engine.profile.resolve()
        if root is None or resolved!=root:
            raise MoveBlocked('No se pudo confirmar el origen')
        io.check_components(root); io.check_components(root.joinpath(*relative_path(rel).parts))
        if not root.is_dir(): raise MoveBlocked('Origen no disponible')
        try: root.joinpath(*relative_path(rel).parts).lstat()
        except FileNotFoundError: return
        raise MoveBlocked('La ruta de origen ha reaparecido')
    def validate_tx(self,t):
        if not isinstance(t,dict) or set(t)!={'schema','id','kind','rel','record','old_sha','old_size','new_sha','source','stage','created'} or t['schema']!=1: raise MoveBlocked('Operación incompatible')
        ident=t['id']; rel=t['rel']; relative_path(rel)
        if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident): raise MoveBlocked('ID de operación inválido')
        r=t['record']; size=record_size(r) if isinstance(r,dict) else None
        if not isinstance(r,dict) or r.get('schema')!=1 or r.get('rel')!=rel or size is None or not valid_hash(r.get('sha256')) or not valid_hash(t['old_sha']) or type(t['old_size']) is not int or t['old_size']<0: raise MoveBlocked('Registro de operación inválido')
        if t['kind']=='delete':
            if r.get('conflict') or r.get('target',rel)!=rel or r['sha256']!=t['old_sha'] or size!=t['old_size'] or any(t[k] is not None for k in ('stage','source','new_sha')): raise MoveBlocked('Eliminación incompatible')
        elif t['kind']=='replace':
            sig=t['source']; sha=t['new_sha']
            if not isinstance(sig,list) or len(sig)!=2 or any(type(v) is not int for v in sig) or sig[0]<0 or not valid_hash(sha): raise MoveBlocked('Nueva versión incompatible')
            from .engine import key
            expected=self.store.conflicts/key(rel)/sha/Path(rel).name
            if t['stage']!=expected.relative_to(self.store.dest).as_posix(): raise MoveBlocked('Temporal incompatible')
            if not r.get('conflict') and (r.get('target',rel)!=rel or r['sha256']!=t['old_sha'] or size!=t['old_size']): raise MoveBlocked('Original no coincide con manifiesto')
        else: raise MoveBlocked('Tipo de operación incompatible')
    def relocate(self,src,dst,sha,size):
        from .engine import ensure_dir,signature
        if self.exists(dst):
            self.verify(dst,sha,size)
            if self.exists(src):
                if io.WINDOWS or not os.path.samefile(src,dst): raise MoveBlocked('Ambas rutas existen; revisión necesaria')
                self.check(); src.unlink(); sync_dir(src.parent)
            return
        if not self.exists(src): raise MoveBlocked('No se encuentra la copia registrada')
        before=self.verify(src,sha,size); ensure_dir(dst.parent); self.check()
        if signature(src.stat())!=before: raise MoveBlocked('Archivo cambiado')
        io.publish_no_replace(src,dst); sync_dir(src.parent); sync_dir(dst.parent); self.verify(dst,sha,size)
    def finish(self,t):
        from .engine import Entry,ensure_dir
        self.validate_tx(t); self.check()
        rel=t['rel']; final=self.path(rel); stash=self.root/'recovery'/t['id']/final.name; io.check_components(stash)
        hist=self.root/'history'/(t['id']+'.json'); io.check_components(hist)
        r=self.store.get(rel); old=t['record']; replacement=t['kind']=='replace'
        committed=read_json(hist)
        if committed is not None:
            if not isinstance(committed,dict) or any(committed.get(k)!=v for k,v in t.items()): raise MoveBlocked('Historial incompatible')
            if replacement:
                if not self.record_ok(r,rel,t['new_sha'],t['source'][0]) or r['source']!=t['source']: raise MoveBlocked('Manifiesto nuevo incompatible')
                self.verify(final,t['new_sha'],t['source'][0])
            elif r is not None or self.exists(final): raise MoveBlocked('Eliminación ya confirmada pero ruta reaparecida')
        else:
            new_record=replacement and self.record_ok(r,rel,t['new_sha'],t['source'][0]) and r['source']==t['source']
            if r!=old and not new_record and not (not replacement and r is None): raise MoveBlocked('Manifiesto modificado durante operación')
            if replacement:
                stage=self.store.dest.joinpath(*t['stage'].split('/')); io.check_components(stage)
                if self.exists(stage): self.verify(stage,t['new_sha'],t['source'][0])
                elif self.exists(stash) and self.exists(final): self.verify(final,t['new_sha'],t['source'][0])
                else: raise MoveBlocked('Falta la nueva versión verificada')
            if not self.exists(stash):
                if r!=old: raise MoveBlocked('Falta original de recuperación')
                self.relocate(final,stash,t['old_sha'],t['old_size'])
            else:
                self.verify(stash,t['old_sha'],t['old_size'])
                if self.exists(final) and not io.WINDOWS and os.path.samefile(final,stash):
                    self.check(); final.unlink(); sync_dir(final.parent)
            if replacement:
                self.relocate(stage,final,t['new_sha'],t['source'][0]); self.check()
                if not new_record: self.store.save(Entry(rel,*t['source']),final,t['new_sha'],before_replace=self.check)
            else:
                if self.exists(final): raise MoveBlocked('Ruta reaparecida durante eliminación')
                if r is not None:
                    self.check(); self.store.record_path(rel).unlink(); sync_dir(self.store.records)
                if self.store.catalog is not None: self.store.catalog.pop(rel.casefold(),None)
            sync_dir(self.store.records); ensure_dir(hist.parent)
            atomic_json(hist,{**t,'completed':time.time(),'recovery_copy':stash.relative_to(self.store.dest).as_posix() if replacement and old.get('conflict') else None},before_replace=self.check); sync_dir(hist.parent)
        # Once the new manifest/history are committed, reclaim the old bytes.
        # A crash during cleanup is idempotent and never deletes a live path.
        if self.exists(stash):
            self.verify(stash,t['old_sha'],t['old_size']); self.check()
            # A legacy conflict manifest proves the variant, not the original.
            # Preserve the displaced legacy primary for explicit later cleanup.
            if not (replacement and old.get('conflict')):
                stash.unlink(); sync_dir(stash.parent)
        self.check(); self.pending.unlink(); sync_dir(self.root)
    def recover(self):
        if not self.exists(self.pending): return False
        if read_json(self.store.meta/'project.json').get('schema')!=2: raise MoveBlocked('Protocolo de operación incompatible')
        self.finish(read_json(self.pending)); return True
    def begin(self,t):
        from .engine import ensure_dir
        self.validate_tx(t); self.upgrade(); ensure_dir(self.root); io.check_components(self.pending)
        if self.exists(self.pending): raise MoveBlocked('Operación pendiente')
        atomic_json(self.pending,t,before_replace=self.check); sync_dir(self.root); sync_dir(self.store.meta)
        try: self.finish(t)
        except MoveBlocked as ex: raise OSError(f'Operación pendiente de recuperar: {ex}') from ex
    def delete(self,rel,record):
        self.check()
        if not self.engine.reconciliation.get('complete') or rel not in self.engine.reconciliation['deleted']:
            raise MoveBlocked('Se requiere una eliminación confirmada por escaneo completo')
        self.source_absent(rel)
        if record!=self.store.get(rel) or not self.record_ok(record,rel,record.get('sha256'),record_size(record)): raise MoveBlocked('Eliminación de historial o registro incompatible; revisión necesaria')
        sha=record['sha256']; size=record_size(record); self.verify(self.path(rel),sha,size); self.source_absent(rel)
        self.begin(dict(schema=1,id=uuid.uuid4().hex,kind='delete',rel=rel,record=record,old_sha=sha,old_size=size,new_sha=None,source=None,stage=None,created=time.time()))
    def replace(self,e,record,stage,sha):
        if not self.engine.reconciliation.get('complete'): raise MoveBlocked('Se requiere un escaneo completo')
        if not record or record!=self.store.get(e.rel): raise MoveBlocked('No se sobrescribe un destino sin manifiesto')
        old_sha,size=self.hash_file(self.path(e.rel)); self.verify(stage,sha,e.size)
        if record.get('conflict'):
            # The old primary predates the latest manifest; do not overwrite
            # unless the recorded variant is still independently intact.
            self.verify(self.store.target(e.rel,record),record['sha256'],record_size(record))
        self.begin(dict(schema=1,id=uuid.uuid4().hex,kind='replace',rel=e.rel,record=record,old_sha=old_sha,old_size=size,new_sha=sha,source=e.sig,stage=stage.relative_to(self.store.dest).as_posix(),created=time.time()))
