"""Restartable, non-overwriting reconciliation of unique file moves."""
from __future__ import annotations
import os, time, uuid
from . import platform_io as io
from .config import RESERVED_META, atomic_json, read_json, safe_relative
from .policy import save_policy, load_policy
from .reconciliation import valid_hash

class MoveBlocked(ValueError): pass

def relative_path(rel):
    p=safe_relative(rel)
    if not p.parts or p.as_posix()!=rel or any(x.casefold() in RESERVED_META or x.endswith((' ','.')) for x in p.parts):
        raise MoveBlocked('Ruta de movimiento no válida')
    return p

def sync_dir(path):
    if not io.WINDOWS:
        fd=os.open(path,os.O_RDONLY | getattr(os,'O_DIRECTORY',0))
        try: os.fsync(fd)
        finally: os.close(fd)

class MoveExecutor:
    def __init__(self,engine):
        self.engine=engine; self.store=engine.store
        self.root=self.store.meta/'moves'; self.pending=self.root/'pending.json'
    def check(self):
        self.engine.check(); self.engine.profile.check_destination(); self.engine.lease.check(force=True)
    def path(self,rel):
        p=self.store.dest.joinpath(*relative_path(rel).parts); io.check_components(p); return p
    def exists(self,p):
        from .engine import no_link_file
        io.check_components(p); return no_link_file(p)
    def verify(self,p,sha,size):
        from .engine import digest,signature
        io.check_components(p)
        with io.stable_reader(p) as f:
            before=signature(os.fstat(f.fileno()))
            if before[0]!=size: raise MoveBlocked(f'Tamaño incompatible: {p.name}')
            actual,n=digest(f,self.engine.check,block=self.engine.block)
            if n!=size or actual!=sha or signature(os.fstat(f.fileno()))!=before:
                raise MoveBlocked(f'SHA-256 incompatible: {p.name}')
        return before
    def record_ok(self,r,rel,sha,size):
        return (isinstance(r,dict) and r.get('schema')==1 and r.get('rel')==rel and r.get('target',rel)==rel and not r.get('conflict') and r.get('sha256')==sha and isinstance(r.get('source'),list) and len(r['source'])==2 and r['source'][0]==size)
    def validate(self,t):
        if not isinstance(t,dict) or set(t)!={'schema','id','old','new','sha256','source','old_record','new_record','duplicate','created'} or t['schema']!=1: raise MoveBlocked('Intención incompatible')
        ident=t['id']; old,new,sha=t['old'],t['new'],t['sha256']; sig=t['source']
        if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident): raise MoveBlocked('Identificador inválido')
        relative_path(old); relative_path(new)
        if old.casefold()==new.casefold() or type(t['duplicate']) is not bool or not valid_hash(sha): raise MoveBlocked('Movimiento incompatible')
        if not isinstance(sig,list) or len(sig)!=2 or any(type(v) is not int for v in sig) or sig[0]<0: raise MoveBlocked('Firma inválida')
        if not self.record_ok(t['old_record'],old,sha,sig[0]) or (t['new_record'] is not None and not self.record_ok(t['new_record'],new,sha,sig[0])): raise MoveBlocked('Manifiesto incompatible')
    def finish(self,t,verified_old=None):
        from .engine import Entry,ensure_dir,signature
        self.validate(t); self.check()
        old,new,sha=t['old'],t['new'],t['sha256']; size,mtime=t['source']
        origin,dest=self.path(old),self.path(new)
        stash=self.root/'duplicates'/t['id']/origin.name; landing=stash if t['duplicate'] else dest
        a,b=self.store.get(old),self.store.get(new)
        if a is not None and a!=t['old_record']: raise MoveBlocked('Manifiesto anterior modificado')
        if b!=t['new_record'] and not (self.record_ok(b,new,sha,size) and b['source']==t['source']): raise MoveBlocked('Manifiesto nuevo modificado')
        if t['duplicate']: self.verify(dest,sha,size)
        if self.exists(origin):
            if a is None: raise MoveBlocked('Ruta anterior reaparecida sin manifiesto')
            if self.exists(landing):
                # POSIX no-replace uses link+unlink; only recover identical inode.
                if io.WINDOWS or not os.path.samefile(origin,landing): raise MoveBlocked('Ambas rutas existen; revisión necesaria')
                self.verify(landing,sha,size); self.check()
                if not os.path.samefile(origin,landing): raise MoveBlocked('Las rutas cambiaron')
                origin.unlink()
            else:
                before=verified_old if verified_old is not None else self.verify(origin,sha,size)
                ensure_dir(landing.parent); self.check()
                if signature(origin.stat())!=before: raise MoveBlocked('El destino anterior cambió')
                io.publish_no_replace(origin,landing)
            sync_dir(origin.parent); sync_dir(landing.parent)
        if not self.exists(landing): raise MoveBlocked('No se encuentra la copia; se mantienen los manifiestos')
        self.verify(landing,sha,size)
        if t['duplicate']: self.verify(dest,sha,size)
        self.check(); self.store.save(Entry(new,size,mtime),dest,sha,before_replace=self.check); sync_dir(self.store.records)
        record=self.store.record_path(old); io.check_components(record); self.check()
        if self.store.get(old) is not None:
            if self.store.get(old)!=t['old_record']: raise MoveBlocked('Manifiesto anterior modificado')
            record.unlink(); sync_dir(self.store.records)
        if self.store.catalog is not None: self.store.catalog.pop(old.casefold(),None)
        history=self.root/'history'/(t['id']+'.json'); ensure_dir(history.parent); io.check_components(history)
        atomic_json(history,{**t,'completed':time.time(),'recovery_copy':stash.relative_to(self.store.dest).as_posix() if t['duplicate'] else None},before_replace=self.check)
        sync_dir(history.parent); self.check(); self.pending.unlink(); sync_dir(self.root)
    def recover(self):
        if not self.exists(self.pending): return False
        if read_json(self.store.meta/'project.json').get('schema')!=2: raise MoveBlocked('Protocolo de movimiento incompatible')
        self.finish(read_json(self.pending)); return True
    def execute(self,g,e):
        from .engine import ensure_dir,signature,digest
        if not g.get('unique') or len(g['old'])!=1 or g['new']!=[e.rel]: raise MoveBlocked('Movimiento ambiguo')
        old,new,sha=g['old'][0],e.rel,g['sha256']; origin,dest=self.path(old),self.path(new)
        src_old=self.engine.source.joinpath(*relative_path(old).parts); src_new=self.engine.source.joinpath(*relative_path(new).parts)
        self.check(); io.check_components(src_old); io.check_components(src_new)
        a,b=self.store.get(old),self.store.get(new)
        if not self.record_ok(a,old,sha,e.size) or (b is not None and not self.record_ok(b,new,sha,e.size)): raise MoveBlocked('Movimiento con historial de versiones o manifiesto incompatible')
        if self.exists(src_old): raise MoveBlocked('Ruta anterior reaparecida')
        with io.stable_reader(src_new) as f:
            io.check_source_handle(f,self.engine.profile.volume_id)
            if signature(os.fstat(f.fileno()))!=e.sig: raise MoveBlocked('Origen cambiado')
            actual,n=digest(f,self.engine.check,block=self.engine.block)
            if actual!=sha or n!=e.size or signature(os.fstat(f.fileno()))!=e.sig: raise MoveBlocked('Origen no coincide')
            if not self.exists(origin): raise MoveBlocked('Falta el destino anterior')
            duplicate=self.exists(dest)
            if duplicate: self.verify(dest,sha,e.size)
            elif b is not None: raise MoveBlocked('Falta el destino nuevo del manifiesto')
            verified_old=self.verify(origin,sha,e.size); self.check()
            if self.exists(src_old) or signature(os.fstat(f.fileno()))!=e.sig: raise MoveBlocked('Origen cambiado')
            marker=read_json(self.store.meta/'project.json')
            if marker.get('schema')==1:
                save_policy(self.store.meta,self.engine.profile.identity,self.engine.policy,self.check,expected=self.engine.policy); sync_dir(self.store.meta)
            elif load_policy(self.store.meta,marker,self.engine.profile.identity)!=self.engine.policy: raise MoveBlocked('Política modificada')
            ensure_dir(self.root); io.check_components(self.pending)
            if self.exists(self.pending): raise MoveBlocked('Movimiento pendiente')
            t={'schema':1,'id':uuid.uuid4().hex,'old':old,'new':new,'sha256':sha,'source':e.sig,'old_record':a,'new_record':b,'duplicate':duplicate,'created':time.time()}
            self.validate(t); atomic_json(self.pending,t,before_replace=self.check); sync_dir(self.root); sync_dir(self.store.meta)
            try: self.finish(t,verified_old=verified_old)
            except MoveBlocked as ex: raise OSError(f'Movimiento pendiente de recuperar: {ex}') from ex
            return t
