"""Non-destructive, resumable backup engine. No GUI dependencies."""
from __future__ import annotations
import hashlib, logging, os, shutil, socket, stat, threading, time, uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from . import platform_io as io
from .config import Profile, atomic_json, read_json, safe_relative

BLOCK = 4*1024*1024
FLUSH = 64*1024*1024
META = '.rodaje-backup'
LOG = logging.getLogger(__name__)
DONE = {'Verificado','Conflicto respaldado'}
LIVE_PHASES = {'Escaneando','Preparado','Copiando','Leyendo origen','Verificando NAS','Comprobando parcial'}
STATUS_TTL = 45
STATUS_INTERVAL = 8

class Interrupted(Exception): pass
class Changed(Exception): pass


def signature(s): return [s.st_size,s.st_mtime_ns]

def read_exact(f,n):
    out = f.read(n)
    while len(out)<n:
        extra=f.read(n-len(out))
        if not extra: break
        out+=extra
    return out

def digest(f, check, report=lambda n:None):
    f.seek(0); h=hashlib.sha256(); n=0
    while True:
        check(); b=f.read(BLOCK)
        if not b: break
        h.update(b); n+=len(b); report(n)
    return h.hexdigest(), n

def key(rel): return hashlib.sha256(rel.casefold().encode('utf-8')).hexdigest()

def ensure_dir(p):
    io.check_components(p)
    p.mkdir(parents=True,exist_ok=True)
    io.check_components(p)

def no_link_file(p):
    try:
        if io.is_link(p): raise OSError(f'Enlace no permitido: {p}')
        if not p.is_file(): raise OSError(f'No es un archivo regular: {p}')
        return True
    except FileNotFoundError: return False

@dataclass
class Entry:
    rel: str
    size: int
    mtime: int
    state: str='Esperando estabilidad'
    detail: str=''
    @property
    def sig(self): return [self.size,self.mtime]

class Lease:
    def __init__(self,f): self.f=f; self.last=0
    def check(self,force=False):
        now=time.monotonic()
        if force or now-self.last>8:
            self.f.seek(0)
            self.f.write(f'{socket.gethostname()} {time.time():.3f}\n'.encode())
            self.f.flush(); os.fsync(self.f.fileno()); self.last=now

class Store:
    def __init__(self,dest):
        self.dest=dest; self.meta=dest/META
        self.records=self.meta/'records'; self.parts=self.meta/'partials'
        self.conflicts=self.meta/'conflicts'; self.snapshot=self.meta/'status.json'
        self.catalog=None
    def prepare(self):
        for p in (self.dest,self.meta,self.records,self.parts,self.conflicts): ensure_dir(p)
        for p in (self.meta/'project.json',self.meta/'lock',self.snapshot):
            io.check_components(p)
    def record_path(self,rel): return self.records/(key(rel)+'.json')
    def get(self,rel):
        p=self.record_path(rel); io.check_components(p)
        d=read_json(p)
        if d and (d.get('schema')!=1 or d.get('rel','').casefold()!=rel.casefold()):
            raise ValueError(f'Manifiesto incompatible: {rel}')
        return d
    def target(self,rel,record):
        t=record.get('target',rel)
        p=safe_relative(t)
        if t.casefold()!=rel.casefold() and tuple(p.parts[:2])!=(META,'conflicts'):
            raise ValueError('Ruta de manifiesto inválida')
        result=self.dest.joinpath(*p.parts); io.check_components(result); return result
    def fast_match(self,e,record):
        if not record or record.get('source')!=e.sig or not record.get('sha256'): return False
        p=self.target(e.rel,record)
        return no_link_file(p) and signature(p.stat())==record.get('destination')
    def load_catalog(self):
        catalog={}
        for p in self.records.glob('*.json'):
            io.check_components(p); d=read_json(p)
            if not isinstance(d,dict) or d.get('schema')!=1 or not d.get('rel') or self.record_path(d['rel'])!=p:
                raise ValueError(f'Manifiesto incompatible: {p.name}')
            catalog[d['rel'].casefold()]=d
        self.catalog=catalog
    def save(self,e,target,sha,conflict=False):
        d={'schema':1,'rel':e.rel,'source':e.sig,'destination':signature(target.stat()),'sha256':sha,'target':target.relative_to(self.dest).as_posix(),'conflict':conflict,'verified_at':time.time(),'computer':socket.gethostname()}
        p=self.record_path(e.rel); io.check_components(p); atomic_json(p,d)
        if self.catalog is not None: self.catalog[e.rel.casefold()]=d
        return d

class Engine:
    def __init__(self,profile:Profile,emit:Callable[[dict],None],stop=None,paused=None,audit=None):
        self.profile=profile; self.emit=emit
        self.stop=stop or threading.Event(); self.paused=paused or threading.Event(); self.audit=audit or threading.Event()
        self.store=Store(profile.destination); self.seen={}; self.entries=[]; self.scan_errors=[]; self.source=None
        self.current={}; self.last_emit=0.; self.last_shared=0.; self.last_snapshot={}; self.lease=None; self.audit_pending=set(); self.audit_mode=False; self.retries={}
        self.message=''; self.phase='Esperando'; self.last_scan=0.; self._last_source=None
        self.session=uuid.uuid4().hex; self.last_remote={}
    def check(self):
        if self.stop.is_set() or self.paused.is_set(): raise Interrupted()
        if self.lease: self.lease.check()
    def snapshot(self):
        groups={}; states={}; verified=total=0; complete=0; conflicts=0
        for e in self.entries:
            total+=e.size; ok=e.state in DONE; verified+=e.size if ok else 0; complete+=int(ok); conflicts+=int(e.state in ('Conflicto respaldado','Conflicto'))
            states[e.state]=states.get(e.state,0)+1
            parts=e.rel.split('/'); group='/'.join(parts[:min(2,len(parts)-1)]) or '(raíz)'
            g=groups.setdefault(group,{'path':group,'bytes':0,'verified':0,'files':0,'done':0}); g['bytes']+=e.size; g['verified']+=e.size if ok else 0; g['files']+=1; g['done']+=int(ok)
        return {'schema':1,'project':self.profile.name,'phase':self.phase,'message':self.message,'host':socket.gethostname(),'time':time.time(),'scan_time':self.last_scan,'source':str(self.source or ''),'destination':str(self.profile.destination),'files':len(self.entries),'complete':complete,'bytes':total,'verified':verified,'conflicts':conflicts,'states':states,'groups':sorted(groups.values(),key=lambda g:g['path'].casefold()),'current':dict(self.current),'errors':self.scan_errors[:100],'rows':[vars(e).copy() for e in self.entries],'backups':list((self.store.catalog or {}).values()),'session':self.session,'shared':False}
    def update(self,force=False,shared=True):
        now=time.monotonic()
        if not force and now-self.last_emit<0.7: return
        self.last_emit=now; d=self.snapshot(); self.last_snapshot=d; self.last_remote={}; self.emit(d)
        if shared and self.lease and (now-self.last_shared>=STATUS_INTERVAL or not self.last_shared):
            self.lease.check()
            try:
                atomic_json(self.store.snapshot,d)
            except OSError as ex:
                # Telemetry is best effort; per-file verified manifests are not.
                LOG.warning('No se pudo publicar estado NAS: %s',ex)
            else: self.last_shared=now
    def idle(self,phase,message,remote=True):
        self.phase=phase; self.message=message; self.current={}
        d=(self.last_remote or self.last_snapshot or self.snapshot()).copy()
        online=False; live=False
        if remote:
            try:
                io.check_components(self.store.snapshot)
                marker=read_json(self.store.meta/'project.json')
                if marker==self.profile.identity:
                    online=True
                    r=read_json(self.store.snapshot)
                    if isinstance(r,dict) and r.get('schema')==1:
                        d=r.copy(); self.last_remote=r.copy(); d['shared']=True
                        age=time.time()-float(r.get('time',0))
                        live=(-5<=age<=STATUS_TTL and r.get('phase') in LIVE_PHASES)
            except (OSError,ValueError,TypeError): online=False
        d.update({'local_phase':phase,'local_message':message,'source':str(self.source or ''),'destination':str(self.profile.destination),'stale':not live,'nas_online':online,'remote_active':live})
        if live:
            d['phase']='Otro ordenador: '+str(d.get('phase','Activo'))
            d['message']=f"{message} · Actividad reciente en {d.get('host','otro equipo')}."
        else:
            d['phase']=phase; d['message']=message
        self.emit(d)
    def scan(self):
        errors=[]; entries=[]; visited=set(); now=time.monotonic(); new_seen={}
        root=self.source
        def walk_error(exc): errors.append(str(exc))
        for base,dirs,files in os.walk(root,followlinks=False,onerror=walk_error):
            self.check(); b=Path(base)
            if self.last_scan: self.update()
            allowed=[]
            for name in sorted(dirs,key=str.casefold):
                p=b/name
                try:
                    if name.casefold()==META.casefold(): raise OSError('Nombre reservado para metadatos de respaldo')
                    if io.is_link(p): raise OSError('Enlace/punto de reanálisis omitido')
                    allowed.append(name)
                except OSError as ex: errors.append(f'{p.relative_to(root)}: {ex}')
            dirs[:]=allowed
            if b!=root:
                try: ensure_dir(self.store.dest.joinpath(*b.relative_to(root).parts))
                except OSError as ex: errors.append(f'{b.relative_to(root)}: {ex}')
            for name in sorted(files,key=str.casefold):
                self.check(); p=b/name; rel=p.relative_to(root).as_posix()
                try:
                    safe_relative(rel)
                    if name.casefold()==META.casefold() or io.is_link(p): raise OSError('Enlace o nombre reservado omitido')
                    s=p.stat(follow_symlinks=False)
                    if not stat.S_ISREG(s.st_mode): raise OSError('No es archivo regular')
                    k=rel.casefold()
                    if k in visited: raise OSError('Colisión de nombres sin distinguir mayúsculas')
                    visited.add(k)
                    e=Entry(rel,s.st_size,s.st_mtime_ns); entries.append(e)
                    old=self.seen.get(k); t=old[1] if old and old[0]==e.sig else now; new_seen[k]=(e.sig,t)
                    record=self.store.get(rel)
                    if self.store.fast_match(e,record) and k not in self.audit_pending and not self.audit_mode:
                        e.state='Conflicto respaldado' if record.get('conflict') else 'Verificado'; e.detail=record['target'] if record.get('conflict') else ''
                    elif now-t>=self.profile.stability_seconds:
                        retry=self.retries.get(k)
                        if retry and retry[0]==e.sig and now<retry[2]: e.state='Error'; e.detail=retry[3]+f' (reintento en {int(retry[2]-now)+1}s)'
                        else: e.state='Pendiente'
                except (OSError,ValueError,TypeError) as ex:
                    errors.append(f'{rel}: {ex}')
                    if entries and entries[-1].rel==rel: entries[-1].state='Error'; entries[-1].detail=str(ex)
        if not root.is_dir(): raise OSError('El disco se desconectó durante el escaneo')
        self.entries=entries; self.seen=new_seen; self.scan_errors=errors; self.last_scan=time.time()
        if self.audit_mode:
            self.audit_pending.update(e.rel.casefold() for e in entries); self.audit_mode=False
        self.audit_pending.intersection_update(visited)
    def progress(self,e,phase,n,start,initial=0):
        self.phase=phase; self.current={'file':e.rel,'phase':phase,'bytes':n,'total':e.size,'speed':max(0,n-initial)/max(.001,time.monotonic()-start)}; self.update()
    def verify_existing(self,e,source,target,sha=None):
        if not no_link_file(target): return None,sha
        if sha is None:
            started=time.monotonic(); sha,n=digest(source,self.check,lambda n:self.progress(e,'Leyendo origen',n,started))
            if n!=e.size or signature(os.fstat(source.fileno()))!=e.sig: raise Changed('Origen modificado durante lectura')
        with io.stable_reader(target) as f:
            before=signature(os.fstat(f.fileno())); started=time.monotonic()
            if before[0]!=e.size: return False,sha
            actual,n=digest(f,self.check,lambda n:self.progress(e,'Verificando NAS',n,started))
            if signature(os.fstat(f.fileno()))!=before: raise Changed('El destino ha cambiado')
        return n==e.size and actual==sha,sha
    def copy_file(self,e,src,final,source_sha=None):
        part=self.store.parts/(key(e.rel)+'.part'); io.check_components(part)
        ensure_dir(final.parent)
        no_link_file(part)
        h=hashlib.sha256(); offset=0; synced=0; start=time.monotonic(); src.seek(0)
        with io.partial_writer(part) as out:
            # Never trust a partial or local state: compare prefix against the actual source.
            plen=os.fstat(out.fileno()).st_size
            while offset<min(plen,e.size):
                self.check(); n=min(BLOCK,plen-offset,e.size-offset); b=read_exact(src,n); saved=read_exact(out,n)
                if len(b)!=n: raise Changed('Origen acortado durante reanudación')
                if b!=saved: break
                h.update(b); offset+=n; self.progress(e,'Comprobando parcial',offset,start)
            self.check(); out.seek(offset); out.truncate(offset); src.seek(offset); synced=offset; initial=offset; start=time.monotonic()
            # Only free space for the remaining suffix is required (server may enforce quotas separately).
            free=shutil.disk_usage(self.store.dest).free
            if free<e.size-offset: raise OSError('Espacio insuficiente en NAS')
            try:
                while offset<e.size:
                    self.check(); b=read_exact(src,min(BLOCK,e.size-offset))
                    if not b: raise Changed('Origen acortado')
                    view=memoryview(b)
                    while view:
                        written=out.write(view)
                        if not written: raise OSError('Escritura incompleta')
                        view=view[written:]
                    h.update(b); offset+=len(b)
                    if offset-synced>=FLUSH:
                        out.flush(); os.fsync(out.fileno()); synced=offset
                    self.progress(e,'Copiando',offset,start,initial)
            finally:
                out.flush(); os.fsync(out.fileno())
        if signature(os.fstat(src.fileno()))!=e.sig: raise Changed('El origen cambió durante copia')
        sha=h.hexdigest()
        if source_sha is not None and source_sha!=sha: raise Changed('Contenido del origen modificado')
        with io.stable_reader(part) as f:
            started=time.monotonic(); actual,n=digest(f,self.check,lambda n:self.progress(e,'Verificando NAS',n,started))
            if n!=e.size or actual!=sha: raise Changed('Verificación SHA-256 fallida; se conserva parcial para reparar')
        if signature(os.fstat(src.fileno()))!=e.sig: raise Changed('El origen cambió durante verificación')
        self.check(); self.lease.check(force=True)
        os.utime(part,ns=(e.mtime,e.mtime))
        io.check_components(final); io.publish_no_replace(part,final)
        # Read final metadata only after atomic publication. Failed manifest writes are recovered by full verification.
        return sha
    def process(self,e):
        p=self.source.joinpath(*safe_relative(e.rel).parts); final=self.store.dest.joinpath(*safe_relative(e.rel).parts)
        io.check_components(p); io.check_components(final); self.check()
        e.state='En curso'; self.current={'file':e.rel,'phase':'Abriendo','bytes':0,'total':e.size,'speed':0}; self.update(force=True)
        with io.stable_reader(p) as src:
            if signature(os.fstat(src.fileno()))!=e.sig: raise Changed('El origen cambió desde el escaneo')
            sha=None; conflict=False; record=self.store.get(e.rel)
            # For audit use recorded target first if it belongs to current signature.
            if record and record.get('source')==e.sig and record.get('conflict'):
                variant=self.store.target(e.rel,record)
                ok,sha=self.verify_existing(e,src,variant)
                if ok:
                    self.check(); self.lease.check(force=True); self.store.save(e,variant,sha,True); e.state='Conflicto respaldado'; e.detail=str(variant); return
            if no_link_file(final):
                ok,sha=self.verify_existing(e,src,final,sha)
                if ok:
                    self.check(); self.lease.check(force=True); self.store.save(e,final,sha); e.state='Verificado'; return
                conflict=True
                if sha is None: raise Changed('No se pudo identificar el nuevo contenido')
                final=self.store.conflicts/key(e.rel)/sha/Path(e.rel).name
                io.check_components(final)
                if no_link_file(final):
                    ok,sha=self.verify_existing(e,src,final,sha)
                    if not ok: raise OSError('La copia de conflicto existente no coincide; intervención manual necesaria')
                    self.check(); self.lease.check(force=True); self.store.save(e,final,sha,True); e.state='Conflicto respaldado'; e.detail=str(final); return
            sha=self.copy_file(e,src,final,sha)
            self.lease.check(force=True); self.store.save(e,final,sha,conflict)
            e.state='Conflicto respaldado' if conflict else 'Verificado'; e.detail=str(final) if conflict else ''
    def cycle(self):
        if self.stop.is_set(): return
        try:
            self.source=self.profile.resolve()
            if str(self.source)!=self._last_source:
                self.seen.clear(); self.store.catalog=None; self._last_source=str(self.source)
            if self.paused.is_set(): self.seen.clear(); self.idle('Pausado','Pausa manual. No se iniciarán transferencias.'); return
            if self.source is None: self.idle('Esperando disco','Conecta el volumen y la carpeta de origen registrados.'); return
            src=self.source.resolve(); dst=self.profile.destination
            if not self.store.dest.parent.is_dir(): self.idle('Esperando NAS','El directorio de red no está disponible.'); return
            if dst==src or src in dst.parents or dst in src.parents: raise ValueError('Origen y destino se solapan')
            self.store.prepare()
            with io.project_lock(self.store.meta/'lock') as lock:
                self.lease=Lease(lock); self.lease.check(force=True)
                try:
                    marker=self.store.meta/'project.json'; saved=read_json(marker)
                    if saved is None: atomic_json(marker,self.profile.identity)
                    elif saved!=self.profile.identity: raise ValueError('El destino ya está asociado a otro disco/carpeta. No se sobrescribirá.')
                    previous=read_json(self.store.snapshot)
                    if self.store.catalog is None or (previous and previous.get('session')!=self.session):
                        self.store.load_catalog()
                    if self.audit.is_set(): self.audit.clear(); self.audit_mode=True
                    self.phase='Escaneando'; self.message='Buscando archivos nuevos o modificados'; self.current={}; self.update(force=True,shared=False); self.scan()
                    self.phase='Preparado'; self.message='Comprobación de archivos'; self.last_shared=0.; self.update(force=True)
                    deadline=time.monotonic()+15
                    for e in self.entries:
                        if e.state!='Pendiente': continue
                        self.check()
                        try: self.process(e); self.audit_pending.discard(e.rel.casefold()); self.retries.pop(e.rel.casefold(),None); self.last_shared=0.
                        except io.BusyFile: e.state='En uso / esperando'; e.detail='Otro proceso tiene abierto el archivo para escritura o acceso incompatible'; self.seen.pop(e.rel.casefold(),None)
                        except Changed as ex: e.state='Esperando estabilidad'; e.detail=str(ex); self.seen.pop(e.rel.casefold(),None)
                        except Interrupted: e.state='Pendiente'; raise
                        except (OSError,ValueError,TypeError) as ex:
                            e.state='Error'; e.detail=str(ex); k=e.rel.casefold(); old=self.retries.get(k); attempts=old[1]+1 if old and old[0]==e.sig else 1; self.retries[k]=(e.sig,attempts,time.monotonic()+min(300,5*2**min(attempts,6)),str(ex)); LOG.warning('%s: %s',e.rel,ex); self.lease.check(force=True)
                        finally: self.current={}
                        self.phase='Preparado'; self.update(force=True)
                        if time.monotonic()>=deadline: break
                    waiting=any(e.state not in DONE for e in self.entries)
                    self.phase='Al día' if not waiting and not self.scan_errors else 'Pendientes / esperando'
                    self.message='Todos los archivos detectados están respaldados' if self.phase=='Al día' else 'Se volverán a comprobar automáticamente los pendientes y errores'
                    self.last_shared=0.; self.update(force=True)
                except Interrupted:
                    self.phase='Pausado' if self.paused.is_set() else 'Interrumpido'
                    self.message='El parcial se conserva para continuar.'; self.current={}; self.last_shared=0.
                    self.update(force=True)
                    raise
                finally: self.lease=None
        except io.BusyFile:
            self.store.catalog=None
            self.idle('Otro ordenador activo','La NAS tiene una sesión de respaldo exclusiva. Mostrando su último estado.')
        except Interrupted:
            self.idle('Pausado' if self.paused.is_set() else 'Deteniendo','El parcial se conserva para continuar.',remote=False)
        except (OSError,ValueError,TypeError) as ex:
            LOG.warning('Ciclo %s: %s',self.profile.name,ex); self.idle('Esperando / error',str(ex))
    def run(self):
        while not self.stop.is_set():
            try: self.cycle()
            except Exception as ex:
                LOG.exception('Error inesperado en %s',self.profile.name); self.idle('Error',str(ex),remote=False)
            self.stop.wait(5)
