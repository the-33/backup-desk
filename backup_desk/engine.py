"""Non-destructive, resumable backup engine. No GUI dependencies."""
from __future__ import annotations
import errno, hashlib, logging, os, shutil, socket, stat, threading, time, uuid
from contextlib import contextmanager, ExitStack
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from . import platform_io as io
from . import io_diag as diag
from .checkpoints import Journal, write_all, flush
from .metrics import TransferMetrics, estimate_info
from .priorities import queue_order
from .policy import Policy, identity_matches, load_policy, policy_revision
from .ignore_rules import IgnoreRules
from .reconciliation import plan_reconciliation, record_size
from .moves import MoveExecutor, MoveBlocked
from .actions import ActionExecutor, decision_path, token_for
from . import requests as project_requests
from dataclasses import asdict
from .telemetry import Observation, PollSlot, LatestPublisher, read_budget
from .config import Profile, atomic_json, read_json, safe_relative, META, RESERVED_META, metadata_dir

BLOCK = 4*1024*1024
FLUSH = 64*1024*1024
LOG = logging.getLogger(__name__)
DONE = {'Verificado','Conflicto respaldado'}
LIVE_PHASES = {'Escaneando','Preparado','Esperando estabilidad','Copiando','Leyendo origen','Verificando NAS','Comprobando parcial','Comprobando checkpoints','Comprobando último checkpoint NAS','Reparando bloques','Verificando temporal NAS','Verificando copia existente','Guardando temporal','Publicando copia','Registrando verificación','Abriendo origen'}
STATUS_TTL = 45
STATUS_INTERVAL = 5
RECONCILE_INTERVAL = 60
REQUEST_INTERVAL = 2
DISCOVERY_INTERVAL = 5
HEARTBEAT_INTERVAL = 3

class Interrupted(Exception): pass
class Changed(Exception): pass
class ProjectBusy(Exception): pass
class LeaseLost(OSError): pass

@contextmanager
def exclusive_project(path):
    # Only failure to acquire the project lock is a project lock conflict.
    with diag.span("lock.lifetime",str(path)), ExitStack() as stack:
        try:
            with diag.span("lock.acquire",str(path)):
                lock=stack.enter_context(io.project_lock(path))
        except io.BusyFile as ex:
            raise ProjectBusy(str(ex)) from ex
        yield lock



def signature(s): return [s.st_size,s.st_mtime_ns]

def read_exact(f,n):
    out = f.read(n)
    while len(out)<n:
        extra=f.read(n-len(out))
        if not extra: break
        out+=extra
    return out

def digest(f, check, report=lambda n:None, block=None):
    f.seek(0); h=hashlib.sha256(); n=0
    while True:
        check(); b=f.read(block or BLOCK)
        if not b: break
        h.update(b); n+=len(b); report(n)
    return h.hexdigest(), n

@diag.traced("telemetry.read")
def read_telemetry(path):
    """Atomic advisory metadata, read with sharing compatible with replacement."""
    import json
    last_error=None; started=time.monotonic()
    for attempt in range(3):
        try:
            io.check_telemetry_components(path)
            if not io.WINDOWS: return read_json(path)
            return json.loads(io.read_shared_bytes(path).decode('utf-8'))
        except FileNotFoundError:
            return None
        except (OSError,ValueError) as ex:
            last_error=ex
            if time.monotonic()-started>=2: break
            if attempt<2: time.sleep(.05*(attempt+1))
    raise last_error


def key(rel): return hashlib.sha256(rel.casefold().encode('utf-8')).hexdigest()

def ensure_dir(p):
    io.check_components(p)
    p.mkdir(parents=True,exist_ok=True)
    io.check_components(p)


def ensure_scan_dir(p):
    # Existing directories require no namespace mutation. Do not retain a
    # cached authorization for later transactions; those keep ensure_dir.
    io.check_components(p)
    if p.is_dir(): return
    ensure_dir(p)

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
    def __init__(self,f,path=None): self.f=f; self.path=path; self.last=0; self.lost=False
    def check(self,force=False):
        if self.lost: raise LeaseLost('Bloqueo de almacenamiento perdido; se requiere una nueva sesión')
        now=time.monotonic()
        if force or now-self.last>8:
            try:
                with diag.span("lock.validate",str(self.path),force=force):
                    diag.call("lock.seek",str(self.path),self.f.seek,0)
                    write_all(self.f,f'{socket.gethostname()} {time.time():.3f}\n'.encode())
                    flush(self.f); self.last=time.monotonic()
            except OSError as ex:
                self.lost=True
                raise LeaseLost(f'No se pudo validar el bloqueo: {ex}') from ex

class Store:
    def __init__(self,dest):
        self.dest=dest; self.catalog=None; self.set_meta(dest/META)
    def set_meta(self,meta):
        self.meta=meta
        self.records=self.meta/'records'; self.parts=self.meta/'partials'
        self.conflicts=self.meta/'conflicts'; self.snapshot=self.meta/'status.json'; self.activity=self.meta/'activity.json'
        self.catalog=None
    def refresh_meta(self):
        meta=metadata_dir(self.dest)
        if meta!=self.meta: self.set_meta(meta)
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
    def target(self,rel,record,check=True):
        t=record.get('target',rel)
        p=safe_relative(t)
        if t.casefold()!=rel.casefold() and tuple(p.parts[:2])!=(self.meta.name,'conflicts'):
            raise ValueError('Ruta de manifiesto inválida')
        result=self.dest.joinpath(*p.parts)
        if check: io.check_components(result)
        return result
    def fast_match(self,e,record,listing=None):
        if not record or record.get('source')!=e.sig or not record.get('sha256'): return False
        p=self.target(e.rel,record,check=listing is None)
        if listing is None: return no_link_file(p) and signature(diag.call("path.stat",str(p),p.stat))==record.get('destination')
        # Read-only scan cache, never used to authorize a write. Windows directory
        # enumeration supplies stat metadata without a separate SMB request per file.
        if p.parent not in listing:
            io.check_components(p.parent)
            files={}
            try:
                with diag.span("directory.scandir",str(p.parent)), os.scandir(p.parent) as children:
                    for child in children:
                        st=diag.call("directory.entry_stat",child.path,child.stat,follow_symlinks=False)
                        if stat.S_ISREG(st.st_mode) and not getattr(st,'st_file_attributes',0)&0x400:
                            files[child.name]=signature(st)
            except FileNotFoundError: pass
            listing[p.parent]=files
        return listing[p.parent].get(p.name)==record.get('destination')
    def load_catalog(self,progress=lambda:None,retry_check=lambda:None):
        catalog={}
        io.check_components(self.records)
        for p in self.records.glob('*.json'):
            progress()
            if io.is_link(p): raise OSError(f'Enlace de manifiesto no permitido: {p}')
            for attempt in range(3):
                try:
                    d=read_json(p)
                    if d is None:raise OSError(f'Manifiesto desaparecido durante lectura: {p.name}')
                    break
                except OSError as ex:
                    if ex.errno not in (errno.EINVAL,errno.EBADF) or attempt==2:raise
                    LOG.warning('Lectura transitoria de manifiesto %s: %s',p.name,ex)
                    progress(); retry_check(); io.check_components(p); time.sleep(.1*(attempt+1))
            if not isinstance(d,dict) or d.get('schema')!=1 or not d.get('rel') or self.record_path(d['rel'])!=p:
                raise ValueError(f'Manifiesto incompatible: {p.name}')
            catalog[d['rel'].casefold()]=d
        self.catalog=catalog
    def save(self,e,target,sha,conflict=False,*,before_replace=None):
        d={'schema':1,'rel':e.rel,'source':e.sig,'destination':signature(target.stat()),'sha256':sha,'target':target.relative_to(self.dest).as_posix(),'conflict':conflict,'verified_at':time.time(),'computer':socket.gethostname()}
        p=self.record_path(e.rel); io.check_components(p); atomic_json(p,d,before_replace=before_replace)
        if self.catalog is not None: self.catalog[e.rel.casefold()]=d
        return d

class Engine:
    def __init__(self,profile:Profile,emit:Callable[[dict],None],stop=None,paused=None,audit=None,client_id="", initial_metrics=None):
        self.profile=profile; self.emit=emit
        self.stop=stop or threading.Event(); self.paused=paused or threading.Event(); self.audit=audit or threading.Event()
        self.store=Store(profile.destination); self.seen={}; self.entries=[]; self.scan_errors=[]; self.source=None
        self.current={}; self.last_emit=0.; self.last_shared=0.; self.last_snapshot={}; self.lease=None; self.audit_pending=set(); self.audit_mode=False; self.retries={}
        self.message=''; self.phase='Esperando'; self.last_scan=0.; self._last_source=None
        self.session=uuid.uuid4().hex; self.client_id=client_id; self.last_remote={}; self.discovery=None; self.finish_file=threading.Event(); self.required_hardware=''
        self._speed_samples=[]; self._speed_key=None; self.last_full=0.
        self.metrics=TransferMetrics(initial_metrics); self.directories=set(); self.last_estimate=None; self.last_estimate_missing=[]; self._published_inventory_time=0.; self._inventory_publish_error=""; self._remote_observations={}
        self.scan_count=0; self.scan_started=0.; self.scan_duration=0.; self._activity={}; self._running=False; self._merged_at=0.; self.local_probe=None; self.wake_discovery=threading.Event(); self._scan_previous=None; self._observer_error=None
        self._poll_slots={}; self._read_budget=read_budget(profile.destination); self._remote_cache={}; self._publisher=None; self._observer_epoch=0; self._reconciling=False; self._writer_blocked_until=0.; self._monitor_reads={}; self._monitor_success={}; self._namespace_verified=False
        self.action_rows={}; self.policy=Policy(); self.policy_revision="legacy"; self.excluded=set(); self.reconciliation={}; self._move_digests={}; self._needs_reconciliation=False
        self.request_confirmations={}; self.published_requests=set(); self.finalized_requests=set(); self.released_requests=set(); self._processed_request_ids=set(); self.wake_reconciliation=threading.Event()
        self.block=profile.transfer_block_mib*1024*1024 if profile.transfer_block_mib else BLOCK
    def check(self):
        if self.stop.is_set() or self.paused.is_set(): raise Interrupted()
        if self.lease: self.lease.check()
    def snapshot(self):
        groups={}; states={}; verified=total=0; complete=0; conflicts=0
        entries=list(self.entries)
        discovery=self.discovery
        if discovery and discovery[0]==str(self.source) and discovery[1]>self.last_scan:
            known={e.rel.casefold():i for i,e in enumerate(entries)}
            # Read-only discovery: never mark new/modified material verified until the main scan.
            for k,e in discovery[2].items():
                idx=known.get(k)
                if idx is None: entries.append(e)
                elif entries[idx].sig!=e.sig and entries[idx].state!='En curso': entries[idx]=e
        for directory in self.directories:
            groups.setdefault(directory,{'path':directory,'bytes':0,'verified':0,'files':0,'done':0})
        for e in entries:
            total+=e.size; ok=e.state in DONE; verified+=e.size if ok else 0; complete+=int(ok); conflicts+=int(e.state in ('Conflicto respaldado','Conflicto'))
            states[e.state]=states.get(e.state,0)+1
            parts=e.rel.split('/')[:-1]
            for group in (['(raíz)'] if not parts else ['/'.join(parts[:i]) for i in range(1,len(parts)+1)]):
                g=groups.setdefault(group,{'path':group,'bytes':0,'verified':0,'files':0,'done':0}); g['bytes']+=e.size; g['verified']+=e.size if ok else 0; g['files']+=1; g['done']+=int(ok)
        result={'schema':1,'project':self.profile.name,'phase':self.phase,'message':self.message,'host':socket.gethostname(),'time':time.time(),'scan_time':self.last_scan,'source':str(self.source or ''),'destination':str(self.profile.destination),'files':len(entries),'complete':complete,'bytes':total,'verified':verified,'conflicts':conflicts,'states':states,'groups':sorted(groups.values(),key=lambda g:g['path'].casefold()),'group_schema':2,'current':dict(self.current),'errors':self.scan_errors[:100],'rows':[vars(e).copy() for e in entries],'backups':list((self.store.catalog or {}).values()),'session':self.session,'client_id':self.client_id,'shared':False,'nas_online':True if self.lease else None,'scan_count':self.scan_count,'scan_duration':self.scan_duration,'scan_elapsed':time.monotonic()-self.scan_started if self.scan_started else 0,'rates':self.metrics.rates.copy(),'source_inventory_complete':bool(self.source and self.last_scan and not self.scan_errors),'inventory_time':time.time()}
        result['excluded_paths']=sorted(self.excluded,key=str.casefold)
        result['reconciliation']=self.reconciliation
        result['conflict_rows']=list(self.action_rows.values())
        discrepancy_paths=set(self.action_rows)
        for group in self.reconciliation.get('moves',[]): discrepancy_paths.update(p.casefold() for p in group['old']+group['new'])
        for group in self.reconciliation.get('unresolved',[]): discrepancy_paths.update(p.casefold() for p in [group['path'],*group['old']])
        discrepancy_paths.update(p.casefold() for p in self.reconciliation.get('unclassified',[]))
        result['conflicts']=len(discrepancy_paths)
        result['identity']=self.profile.identity
        result['policy']=asdict(self.policy)
        result['policy_revision']=self.policy_revision
        result['request_confirmations']=dict(self.request_confirmations)
        if self._needs_reconciliation or self.reconciliation.get('complete') is False or (discovery and discovery[0]==str(self.source) and discovery[1]>self.last_scan and {e.rel.casefold():e.sig for e in self.entries}!={k:e.sig for k,e in discovery[2].items()}):
            result['source_inventory_complete']=False
            result['reconciliation']={'complete':False}
            result['conflict_rows']=list((self.last_snapshot or {}).get('conflict_rows',[]))
        if self._scan_previous is not None:
            # This is presentation only, never input to queue or verification.
            for k in ('files','complete','bytes','verified','conflicts','states','groups','rows','backups','scan_time','inventory_time','source_inventory_complete','excluded_paths','reconciliation','conflict_rows','policy','policy_revision','request_confirmations'):
                if k in self._scan_previous: result[k]=self._scan_previous[k]
            result['group_schema']=self._scan_previous.get('group_schema',1)
            result['inventory_time']=self._scan_previous.get('inventory_time',self._scan_previous.get('time',0))
            result['source_inventory_complete']=bool(self._scan_previous.get('source_inventory_complete'))
            result['inventory_reconciling']=True
        if self._reconciling and self._scan_previous is None:
            result.update(inventory_reconciling=True,source_inventory_complete=False,inventory_time=0)
        if not result.get('inventory_reconciling'):
            value, missing=estimate_info(result)
            if value is not None: self.last_estimate=value; self.last_estimate_missing=missing
        result['estimated_seconds']=self.last_estimate; result['estimated_missing']=list(self.last_estimate_missing)
        return result
    def update(self,force=False,shared=True,publish=False):
        now=time.monotonic()
        self._activity={'schema':1,'session':self.session,'client_id':self.client_id,'host':socket.gethostname(),
                        'identity':self.profile.identity,'phase':self.phase,'message':self.message,'current':dict(self.current),'progress_time':time.time(),'scan_count':self.scan_count,'rates':self.metrics.rates.copy(),'estimated_seconds':self.last_estimate,'estimated_missing':list(self.last_estimate_missing)}
        if not force and not publish and now-self.last_emit<0.25: return
        self.last_emit=now
        if publish or not self.last_snapshot or now-self.last_full>=1 or (shared and self.lease and now-self.last_shared>=STATUS_INTERVAL):
            d=self.snapshot(); self.last_full=now
        else:
            d={**self.last_snapshot,'phase':self.phase,'message':self.message,'time':time.time(),'current':dict(self.current),'scan_count':self.scan_count,'rates':self.metrics.rates.copy(),'scan_elapsed':now-self.scan_started if self.scan_started else 0}
        if not d.get('inventory_reconciling'):
            value, missing=estimate_info(d)
            if value is not None: self.last_estimate=value; self.last_estimate_missing=missing
        d['estimated_seconds']=self.last_estimate; d['estimated_missing']=list(self.last_estimate_missing)
        self._activity={**self._activity,'estimated_seconds':self.last_estimate,'estimated_missing':list(self.last_estimate_missing)}
        self.last_snapshot=d; self.last_remote={}; self.emit(d)
        if shared and self.lease and not self._reconciling and (publish or now-self.last_shared>=STATUS_INTERVAL or not self.last_shared):
            self.last_shared=now
            if self._publisher is not None:
                self._publisher.submit(d)
            else:
                self.lease.check()
                self._publish_inventory(d)
    @diag.engine_span("telemetry.publish")
    def _write_telemetry(self,path,data):
        # Only advisory, replaceable JSON. Unlike checkpoints, manifests and
        # project identity, it need not survive power loss. Keep atomic rename.
        started=time.monotonic(); lease=self.lease
        def guard():
            if lease is None or self.lease is not lease or lease.lost:
                raise LeaseLost('Publicación de telemetría cancelada: sesión perdida')
        try:
            guard(); io.check_telemetry_components(path)
            atomic_json(path,data,durable=False,before_replace=guard)
        finally:
            elapsed=time.monotonic()-started
            if elapsed>=2: LOG.warning('Publicación %s: %.2f s',path.name,elapsed)
    def _publish_inventory(self,d):
        if self.lease is None or self.lease.lost: return
        try:
            self._write_telemetry(self.store.snapshot,d)
        except OSError as ex:
            self._inventory_publish_error=str(ex)
            LOG.warning('No se pudo publicar estado NAS: %s',ex)
        else:
            self._published_inventory_time=d.get('inventory_time',0); self._inventory_publish_error=''
            if d.get('source_inventory_complete') and not d.get('inventory_reconciling'):
                self.published_requests.update(self.finalized_requests.intersection(d.get('request_confirmations',{})))
    @contextmanager
    def heartbeat(self):
        # Both publishers are scoped to this lease. No background metadata
        # writes after we relinquish ownership; a pending OS request may take
        # its server timeout to return. The inventory never blocks copying.
        done=threading.Event()
        path=self.store.activity
        def run():
            while not done.is_set():
                if self.lease is None or self.lease.lost: break
                try:
                    self._write_telemetry(path,{**self._activity,'time':time.time(),
                        'inventory_time':self._published_inventory_time,'inventory_publish_error':self._inventory_publish_error})
                except OSError as ex: LOG.warning('Heartbeat NAS: %s',ex)
                done.wait(HEARTBEAT_INTERVAL)
        worker=threading.Thread(target=run,daemon=True,name='backup-heartbeat')
        self._publisher=LatestPublisher(self._publish_inventory)
        worker.start()
        try: yield
        except OSError:
            self.lease.lost=True
            raise
        finally:
            done.set(); self._publisher.close(); worker.join(); self._publisher=None
    def _observe(self,kind,path,read,interval=2.,max_age=10.):
        read=diag.observer_read(self,kind,path,read)
        if self._running:
            slot=self._poll_slots.setdefault(kind,PollSlot(self._read_budget))
            key=(self._observer_epoch,str(path)) if kind in ('heartbeat','inventory','lock','request-inbox') else str(path)
            return slot.poll(key,read,interval,max_age)
        # Synchronous single-cycle API used for explicit one-shot calls.
        started=time.monotonic()
        try: return Observation(read(),completed=time.monotonic(),duration=time.monotonic()-started)
        except (OSError,ValueError,TypeError) as ex: return Observation(error=str(ex),completed=time.monotonic(),duration=time.monotonic()-started)
    def _reset_remote(self):
        self._remote_cache.clear(); self._remote_observations.clear(); self.last_remote={}; self._observer_epoch+=1
        self._monitor_reads.clear(); self._monitor_success.clear()
    def _record_observation(self,kind,obs,good):
        now=time.monotonic()
        if good and obs.completed: self._monitor_success[kind]=obs.completed
        self._monitor_reads[kind]={'ok':bool(good),'pending':obs.pending,'duration':obs.duration,
            'age':max(0,now-obs.completed) if obs.completed else None,
            'last_ok_age':max(0,now-self._monitor_success[kind]) if kind in self._monitor_success else None}
    def _observe_payload(self,kind,path,errors,marker_ok=True):
        obs=self._observe(kind,path,lambda:read_telemetry(path),2)
        v=obs.value
        good=isinstance(v,dict) and v.get('schema')==1
        if good and not (v.get('identity')==self.profile.identity if 'identity' in v else marker_ok):
            errors.append(f'{kind}: identidad de estado no confirmada'); good=False
        # A long request may return an old cached response. Do not treat it
        # as new evidence of activity just because it has finally completed.
        timely=obs.duration<=STATUS_TTL
        if good and not obs.error:
            try:
                stamp=float(v.get('time',0))
                if not 0<stamp<1e12: raise ValueError('timestamp inválido')
                old=self._remote_cache.get(kind)
                if old and all(v.get(k)==old.get(k) for k in ('session','client_id','host')) and stamp<float(old.get('time',0)):
                    good=False; errors.append(f'{kind}: estado anterior al último conocido')
                else:
                    self._remote_cache[kind]=v
                    if timely: self._recent_telemetry(kind,v)
            except (TypeError,ValueError): good=False; errors.append(f'{kind}: fecha de estado no válida')
        elif v is not None: errors.append(f'{kind}: esquema de estado no válido')
        if not timely: errors.append(f'{kind}: lectura lenta ({obs.duration:.1f} s)')
        if obs.error: errors.append(f'{kind}: {obs.error}')
        if not good and obs.pending: errors.append(f'{kind}: consulta pendiente')
        # Long responses are historical, even if they contain valid JSON.
        self._record_observation(kind,obs,good and timely and not obs.error)
        return self._remote_cache.get(kind),good and timely and not obs.error

    def _recent_telemetry(self,kind,value):
        """Accept changing timestamps even when the two Windows clocks differ.

        A first out-of-window observation alone is not evidence of activity.
        This is advisory activity, never proof of ownership or authorization.
        """
        stamp=float(value.get('time',0)); now=time.monotonic()
        identity=(value.get('session'),value.get('client_id'),value.get('host'),stamp)
        previous=self._remote_observations.get(kind)
        age=time.time()-stamp
        if previous is None:
            self._remote_observations[kind]=(identity,now,False,now+max(0,STATUS_TTL-max(0,age)) if -5<=age<=STATUS_TTL else now-1)
        elif previous[0]!=identity:
            if previous[0][:3]==identity[:3]:
                if stamp<=previous[0][3]: return False
                # A long gap followed by an older sample is not proof of
                # fresh activity. A second timely advance can establish it.
                plausible=-5<=age<=STATUS_TTL
                advanced=now-previous[1]<=STATUS_TTL
                deadline=now+STATUS_TTL if advanced else now+max(0,STATUS_TTL-max(0,age)) if plausible else now-1
                self._remote_observations[kind]=(identity,now,advanced,deadline)
            else:
                self._remote_observations[kind]=(identity,now,False,now+max(0,STATUS_TTL-max(0,age)) if -5<=age<=STATUS_TTL else now-1)
        seen=self._remote_observations[kind]
        return seen[0]==identity and now<=seen[3]

    def idle(self,phase,message,remote=True,lock_busy=False):
        """Observe committed snapshots, never probe the writer's exclusive handle.

        Activity is advisory, not proof of ownership. A reader can send an intent
        from a complete, currently readable inventory; the writer still verifies
        identity, revision and content token under its real exclusive lease.
        """
        self.phase=phase; self.message=message; self.current={}
        d=(self.last_remote or self.last_snapshot or self.snapshot()).copy()
        online=None; live=False; reported=False; delayed=False; errors=[]
        fresh_inventory=False; lagging=True; identity_ok=False; announced_phase=None; identity_mismatch=False
        if remote:
            try:
                marker_path=self.store.meta/'project.json'
                # Legacy snapshots need this marker; new snapshots carry their own
                # identity. A slow marker must not gate either read channel.
                marker_obs=self._observe('marker',marker_path,lambda:read_telemetry(marker_path),30,90)
                marker=marker_obs.value
                marker_ok=identity_matches(self.profile.identity,marker) and marker_obs.duration<=STATUS_TTL and not marker_obs.error
                self._record_observation('marker',marker_obs,marker_ok)
                wrong_marker=isinstance(marker,dict) and not identity_matches(self.profile.identity,marker)
                if wrong_marker:
                    self._reset_remote(); d=self.snapshot(); online=False; identity_mismatch=True
                    errors.append('La identidad del respaldo no coincide')
                else:
                    a,heartbeat_ok=self._observe_payload('heartbeat',self.store.activity,errors,marker_ok)
                    r,fresh_inventory=self._observe_payload('inventory',self.store.snapshot,errors,marker_ok)
                    identity_ok=marker_ok or bool((heartbeat_ok and a and a.get('identity')==self.profile.identity) or (fresh_inventory and r and r.get('identity')==self.profile.identity))
                    online=True if identity_ok else None
                    if r is not None:
                        d=r.copy(); self.last_remote=r.copy()
                    d['shared']=True
                    d['inventory_time']=d.get('inventory_time',d.get('time',0)) if r is not None else 0
                    # Age of a successful read is independent of age of publication.
                    # No newer heartbeat alone invalidates a complete inventory.
                    lagging=not fresh_inventory
                    inventory_recent=bool(r is not None and fresh_inventory and self._recent_telemetry('inventory',r))
                    heartbeat_recent=bool(a is not None and heartbeat_ok and self._recent_telemetry('heartbeat',a))
                    heartbeat_used=False
                    if a is not None:
                        d['heartbeat_time']=a.get('time',0)
                        same_session=r is not None and all(a.get(k)==r.get(k) for k in ('session','host','client_id'))
                        newer=r is None or float(a.get('time',0))>=float(r.get('time',0))
                        if (heartbeat_recent and (newer or self._remote_observations.get('heartbeat',(None,None,False))[2] and not same_session)) or (newer and not inventory_recent):
                            heartbeat_used=True
                            d.update({k:a[k] for k in ('phase','message','current','time','scan_count','rates','host','client_id','session','estimated_seconds','estimated_missing','progress_time') if k in a})
                            # Only evidence of a newer *published inventory*, or
                            # explicit failure, is relevant. Session/heartbeat age
                            # is not an inventory revision.
                            lagging=bool(lagging or a.get('inventory_time',0)>d['inventory_time'] or a.get('inventory_publish_error'))
                            if a.get('inventory_publish_error'):errors.append('Publicación remota: '+str(a['inventory_publish_error']))
                    remote_id=d.get('client_id')
                    same_host=(remote_id==self.client_id if remote_id and self.client_id else str(d.get('host','')).casefold()==socket.gethostname().casefold())
                    candidate=not same_host and bool(d.get('host')) and d.get('phase') in LIVE_PHASES
                    recent=heartbeat_recent if heartbeat_used else inventory_recent
                    live=bool(candidate and recent and identity_ok)
                    delayed=bool(candidate and not live)
                    reported=live or delayed
                    announced_phase=d.get('phase') if reported else None
                    if delayed: errors.append('Última actividad remota sin actualizar')
                    if not marker_ok and not identity_ok:errors.append('Identidad del respaldo: '+(marker_obs.error or 'consulta pendiente'))
                    if not identity_ok:fresh_inventory=False
            except (OSError,ValueError,TypeError) as ex:
                online=None; errors.append(str(ex)); fresh_inventory=False
            error='; '.join(errors)
            if error and error!=self._observer_error: LOG.warning('Monitor NAS %s: %s',self.profile.name,error)
            self._observer_error=error or None
        # A local error must not present previously cached rows as freshly read.
        d.update({'local_phase':phase,'local_message':message,'source':str(self.source or ''),'destination':str(self.profile.destination),'stale':not live,'nas_online':online,'remote_active':live,'remote_reported':reported,'remote_delayed':delayed,'lock_busy':lock_busy,'lock_observation':True if lock_busy else None,'monitor_error':'; '.join(errors),'inventory_read_ok':fresh_inventory,'inventory_lagging':lagging,'monitor_reads':{k:v.copy() for k,v in self._monitor_reads.items()},'remote_phase':announced_phase,'remote_progress_delayed':False,'identity_mismatch':identity_mismatch})
        if live:
            d['phase']='Actividad remota: '+str(announced_phase)
            d['message']=f"Local: {message} · {d.get('host','otro equipo')}: {d.get('message') or announced_phase} · según telemetría."
            if d.get('progress_time') and d.get('current') and float(d.get('time',0))-float(d['progress_time'])>STATUS_TTL:
                d['remote_progress_delayed']=True; d['current']={**d['current'],'speed':0}; d['message']+=' Sin avance reciente.'
        elif lock_busy:
            d['phase']='Esperando bloqueo de la NAS'; d['message']='Bloqueo de escritura ocupado; se reintentará sin forzar el desbloqueo.'
            if d.get('client_id')==self.client_id:d['message']+=' Último estado de este equipo.'
        elif delayed:
            d['phase']='Actividad remota sin actualizar: '+str(announced_phase); d['message']=message+' · Última actividad anunciada; esperando actualización.'
        elif remote and online is not True and phase!='Pausado':
            d['phase']='Esperando NAS' if errors else phase; d['message']=message+' · Identidad o acceso sin confirmar.'
        else:
            d['phase']=phase; d['message']=message
            if remote and phase!='Pausado' and fresh_inventory and d.get('source_inventory_complete') and d.get('conflicts'):
                d['phase']='Conflictos pendientes'; d['message']+=f" · {d['conflicts']} conflictos en el inventario compartido."
        if remote and not fresh_inventory:d['message']+=' · Inventario sin confirmar; se conserva el último disponible.'
        elif remote and lagging:d['message']+=' · Inventario pendiente de sincronizar.'
        if errors:d['message']+=' · '+errors[0]
        self.emit(d)
    def observe_without_disk(self):
        def locate():
            self.profile.check_destination()
            if not diag.call("path.is_dir",str(self.store.dest.parent),self.store.dest.parent.is_dir):raise FileNotFoundError('El almacenamiento de destino no está disponible')
            return metadata_dir(self.store.dest)
        result=self._observe('namespace',self.store.dest,locate,30,90)
        good=result.value is not None and not result.error and result.duration<=STATUS_TTL
        self._record_observation('namespace',result,good)
        if good:
            if result.value!=self.store.meta:
                self.store.set_meta(result.value); self._reset_remote()
            self._namespace_verified=True
        elif not self._namespace_verified:
            self.idle('Esperando NAS','No se pudo consultar el respaldo: '+(result.error or 'Consulta del almacenamiento pendiente'),remote=False)
            return
        elif result.error and ('Dos directorios' in result.error or 'no válidos' in result.error or 'no coincide' in result.error):
            self._namespace_verified=False; self._reset_remote()
            self.idle('Esperando NAS',result.error,remote=False);return
        # With a known namespace, a slow directory query is independent of
        # status reads; every new snapshot still carries/validates identity.
        self.idle('Pausado' if self.paused.is_set() else 'Esperando disco',
                  'Pausa manual.' if self.paused.is_set() else 'Conecta el volumen y la carpeta de origen registrados.')
    def scan_check(self):
        self.check()
        if self.finish_file.is_set(): raise Interrupted()
    @diag.engine_span("writer.scan")
    def scan(self):
        errors=[]; entries=[]; visited=set(); new_seen={}; listing={}; directories=set(); excluded=set()
        root=self.source; rules=IgnoreRules(self.policy.bckignore,self.policy.respect_gitignore)
        def walk_error(exc): errors.append(str(exc))
        for base,dirs,files in os.walk(root,followlinks=False,onerror=walk_error):
            self.scan_check(); b=Path(base)
            rel_dir=b.relative_to(root).as_posix() if b!=root else ""
            rules.enter(rel_dir,b)
            self.update()
            allowed=[]
            for name in sorted(dirs,key=str.casefold):
                p=b/name
                try:
                    if name.casefold() in RESERVED_META: raise OSError('Nombre reservado para metadatos de respaldo')
                    if io.is_link(p): raise OSError('Enlace/punto de reanálisis omitido')
                    allowed.append(name)
                except OSError as ex: errors.append(f'{p.relative_to(root)}: {ex}')
            dirs[:]=allowed
            if b!=root and not rules.decide(rel_dir,True).excluded:
                directories.add(rel_dir)
                self.check(); ensure_scan_dir(self.store.dest.joinpath(*b.relative_to(root).parts))
            for name in sorted(files,key=str.casefold):
                self.scan_check(); self.scan_count+=1; self.message=f'Escaneando · {self.scan_count} archivos examinados'; self.update(); p=b/name; rel=p.relative_to(root).as_posix()
                try:
                    safe_relative(rel)
                    if name.casefold() in RESERVED_META or io.is_link(p): raise OSError('Enlace o nombre reservado omitido')
                    s=p.stat(follow_symlinks=False)
                    if not stat.S_ISREG(s.st_mode): raise OSError('No es archivo regular')
                    k=rel.casefold()
                    if k in visited: raise OSError('Colisión de nombres sin distinguir mayúsculas')
                    visited.add(k)
                    if rules.decide(rel).excluded:
                        excluded.add(k); continue
                    e=Entry(rel,s.st_size,s.st_mtime_ns); entries.append(e)
                    observed=time.monotonic(); old=self.seen.get(k); t=old[1] if old and old[0]==e.sig else observed; new_seen[k]=(e.sig,t)
                    record=(self.store.catalog or {}).get(k)
                    try: matched=self.store.fast_match(e,record,listing)
                    except OSError as ex: raise LeaseLost(f'Error consultando destino durante escaneo: {ex}') from ex
                    if matched and k not in self.audit_pending and not self.audit_mode:
                        e.state='Conflicto respaldado' if record.get('conflict') else 'Verificado'; e.detail=record['target'] if record.get('conflict') else ''
                    elif observed-t>=self.profile.stability_seconds:
                        retry=self.retries.get(k)
                        if retry and retry[0]==e.sig and observed<retry[2]: e.state='Error'; e.detail=retry[3]+f' (reintento en {int(retry[2]-observed)+1}s)'
                        else: e.state='Pendiente'
                    else: e.detail=f'Estabilidad: faltan {max(1,int(self.profile.stability_seconds-(observed-t)+.999))} s (al escanear)'
                except LeaseLost: raise
                except (OSError,ValueError,TypeError) as ex:
                    errors.append(f'{rel}: {ex}')
                    if entries and entries[-1].rel==rel: entries[-1].state='Error'; entries[-1].detail=str(ex)
        if not root.is_dir(): raise OSError('El disco se desconectó durante el escaneo')
        catalog=self.store.catalog or {}
        self.excluded={r['rel'] for k,r in catalog.items() if k in excluded or rules.decide(r['rel']).excluded}
        self.entries=entries; self.directories=directories; self.seen=new_seen; self.scan_errors=errors; self.last_scan=time.time()
        self._needs_reconciliation=False
        self._plan_reconciliation()
        self.last_scan=time.time()
        if self.audit_mode:
            self.audit_pending.update(e.rel.casefold() for e in entries); self.audit_mode=False
        self.audit_pending.intersection_update(e.rel.casefold() for e in entries)
    def _plan_reconciliation(self):
        cache={}
        def source_digest(e):
            if e.state not in DONE and e.state!='Pendiente': return None
            path=self.source.joinpath(*safe_relative(e.rel).parts)
            self.scan_check()
            try:
                io.check_components(path)
                with io.stable_reader(path) as f:
                    io.check_source_handle(f,self.profile.volume_id)
                    before=os.fstat(f.fileno())
                    if signature(before)!=e.sig: return None
                    # Classification-only cache; not evidence authorizing a write.
                    k=(e.rel.casefold(),e.size,e.mtime,before.st_ctime_ns,before.st_ino)
                    if k in self._move_digests:
                        cache[k]=self._move_digests[k]; return cache[k]
                    self.message=f'Comprobando posible movimiento: {e.rel}'; self.update()
                    sha,n=digest(f,self.scan_check,block=self.block)
                    if n!=e.size or signature(os.fstat(f.fileno()))!=e.sig: return None
                    cache[k]=sha; return sha
            except LeaseLost: raise
            except (OSError,ValueError): return None
        self.reconciliation=plan_reconciliation(self.entries,self.store.catalog or {},self.excluded,source_digest,
                                 complete=not self.scan_errors,detect_moves=self.policy.detect_moves)
        self._move_digests=cache
        # Do not recopy a candidate until verified and committed.
        held={p.casefold() for group in self.reconciliation['moves'] for p in group['new']}
        waiting={v['path'].casefold() for v in self.reconciliation['unresolved']}
        case_changes={p.casefold() for g in self.reconciliation['moves'] if g.get('case_only') for p in g['new']}
        for e in self.entries:
            k=e.rel.casefold()
            if k in case_changes:
                e.state='Movimiento pendiente'; e.detail='Cambio de mayúsculas/minúsculas: revisión necesaria'; continue
            if e.state in DONE: continue
            if k in held:
                e.state='Movimiento pendiente'; e.detail='Coincidencia SHA-256 con un manifiesto de otra ruta; pendiente de verificar el destino y reconciliar'
            elif k in waiting and e.state in ('Pendiente','Esperando estabilidad'):
                e.state='Movimiento por comprobar'; e.detail='Posible coincidencia de tamaño; se comprobará el contenido antes de copiar'
    def _execute_moves(self):
        if not self.reconciliation.get('complete'): return
        executor=MoveExecutor(self); remaining=[]; completed=[]
        entries={e.rel.casefold():e for e in self.entries}
        for group in self.reconciliation['moves']:
            if not group.get('unique'):
                remaining.append(group); continue
            e=entries[group['new'][0].casefold()]
            self.message=f'Reconciliando movimiento: {e.rel}'; self.update()
            try: tx=executor.execute(group,e)
            except MoveBlocked as ex:
                remaining.append({**group,'reason':str(ex)})
                if e.state not in DONE: e.state='Movimiento pendiente'; e.detail=str(ex)
                continue
            e.state='Verificado'; e.detail=''; self.audit_pending.discard(e.rel.casefold())
            completed.append({'old':tx['old'],'new':tx['new'],'duplicate':tx['duplicate']})
            LOG.info('Movimiento reconciliado %s -> %s (duplicado: %s)',tx['old'],tx['new'],tx['duplicate'])
        self.reconciliation['moves']=remaining; self.reconciliation['completed_moves']=completed
        done_paths={x['new'].casefold() for x in completed}
        self.reconciliation['modified']=[p for p in self.reconciliation['modified'] if p.casefold() not in done_paths]

    def _apply_policies(self):
        self.action_rows={}
        if not self.reconciliation.get('complete'): return
        self.message='Revalidando conflictos y políticas compartidas'; self.update(force=True,shared=False)
        executor=ActionExecutor(self)
        self._prune_decisions()
        for rel in self.reconciliation['deleted']:
            record=(self.store.catalog or {}).get(rel.casefold())
            if record is None: continue
            row=executor.decision('deleted',rel,record,None)
            if row['action']=='keep':
                if row['editable']: continue  # explicit manual resolution
                row['state']='kept'
            elif row['action']=='delete':
                self.message=f'Aplicando eliminación verificada: {rel}'; self.update(shared=False)
                try: executor.delete(rel,record)
                except MoveBlocked as ex: row.update(state='blocked',error=str(ex))
                else: continue
            self.action_rows[rel.casefold()]=row
        for e in self.entries:
            record=(self.store.catalog or {}).get(e.rel.casefold())
            if not record or (record.get('source')==e.sig and not record.get('conflict')): continue
            if e.state.startswith('Movimiento'): continue
            row=executor.decision('modified',e.rel,record,e.sig)
            if row['action']=='keep' and row['editable']:
                if e.state!='Conflicto respaldado': e.state='Conflicto conservado'; e.detail='Decisión manual: conservar original'
                continue
            if row['action']=='pending' and e.state=='Conflicto respaldado':
                # Already verified variant: the pending decision must not erase
                # its verification status or trigger another transfer.
                e.detail='Versión respaldada; pendiente de decisión'
            elif row['action']=='replace' and e.state=='Conflicto respaldado':
                e.state='Pendiente'
            elif row['action']=='keep_both' and e.state=='Conflicto respaldado':
                row['state']='kept'
                if row['editable']: continue
            self.action_rows[e.rel.casefold()]=row

    def _prune_decisions(self):
        # A decision is for a particular observed discrepancy, not permission
        # to act on a future disappearance after the file has reappeared.
        directory=self.store.meta/'decisions'; io.check_components(directory)
        present={e.rel.casefold():e for e in self.entries}
        deleted={p.casefold() for p in self.reconciliation['deleted']}
        for path in directory.glob('*.json'):
            self.scan_check(); io.check_components(path); d=read_json(path)
            if not isinstance(d,dict) or not isinstance(d.get('rel'),str) or decision_path(self.store,d['rel'])!=path or d.get('kind') not in ('deleted','modified'):
                raise ValueError('Decisión persistente incompatible')
            rel=d['rel']; k=rel.casefold(); record=(self.store.catalog or {}).get(k); e=present.get(k)
            valid=(d['kind']=='deleted' and k in deleted and record is not None) or (d['kind']=='modified' and e is not None and (record is None or record.get('source')!=e.sig or record.get('conflict')))
            source=e.sig if d['kind']=='modified' and e is not None else None
            if not valid or d.get('token')!=token_for(d['kind'],rel,record,source,self.policy,self.policy_revision):
                self.lease.check(force=True); path.unlink()

    def _record_conflict_result(self,e,record,action,manual):
        k=e.rel.casefold()
        if manual:
            # Bind resolution to the new manifest, not just its former token.
            path=decision_path(self.store,e.rel); io.check_components(path)
            if action=='keep_both' and record.get('conflict'):
                self.lease.check(force=True)
                atomic_json(path,{'schema':1,'rel':e.rel,'kind':'modified','token':token_for('modified',e.rel,record,e.sig,self.policy,self.policy_revision),'action':action},before_replace=lambda:self.lease.check(force=True))
            self.action_rows.pop(k,None)
        elif record.get('conflict'):
            row=ActionExecutor(self).decision('modified',e.rel,record,e.sig); row['state']='kept'; self.action_rows[k]=row
        else: self.action_rows.pop(k,None)

    def progress(self,e,phase,n,start,initial=0):
        token=(e.rel,phase,start)
        now=time.monotonic()
        transition=token!=self._speed_key
        if transition: self._speed_key=token; self._speed_samples=[(start,initial)]
        if now-self._speed_samples[-1][0]>=.25: self._speed_samples.append((now,n))
        self._speed_samples=[v for v in self._speed_samples if now-v[0]<=8] or [(start,initial)]
        t,b=self._speed_samples[0]; speed=max(0,n-b)/max(.001,now-t)
        self.metrics.observe(token,phase,n,now,start,initial)
        self.phase=phase; self.message=f'{phase}: {e.rel}'; self.current={'file':e.rel,'phase':phase,'bytes':n,'total':e.size,'speed':speed}
        self.update(force=transition)
    def verify_existing(self,e,source,target,sha=None):
        if not no_link_file(target): return None,sha
        if sha is None:
            started=time.monotonic(); self.progress(e,'Leyendo origen',0,started)
            sha,n=digest(source,self.check,lambda n:self.progress(e,'Leyendo origen',n,started),self.block)
            if n!=e.size or signature(os.fstat(source.fileno()))!=e.sig: raise Changed('Origen modificado durante lectura')
        started=time.monotonic(); self.progress(e,'Verificando copia existente',0,started)
        with io.stable_reader(target) as f:
            before=signature(os.fstat(f.fileno()))
            if before[0]!=e.size: return False,sha
            actual,n=digest(f,self.check,lambda n:self.progress(e,'Verificando copia existente',n,started),self.block)
            if signature(os.fstat(f.fileno()))!=before: raise Changed('El destino ha cambiado')
        return n==e.size and actual==sha,sha
    def _verify_partial(self,e,part,expected):
        """One full independent read, computing both file and extent digests."""
        h=hashlib.sha256(); bad=[]; offset=0; started=time.monotonic()
        self.progress(e,'Verificando temporal NAS',0,started)
        with io.stable_reader(part) as f:
            before=signature(os.fstat(f.fileno()))
            if before[0]!=e.size: raise Changed('Tamaño del temporal incorrecto')
            for i,sha in enumerate(expected):
                chunk=hashlib.sha256(); end=min(e.size,(i+1)*FLUSH)
                while offset<end:
                    self.check(); n=min(self.block,end-offset); b=read_exact(f,n)
                    if len(b)!=n: raise Changed('Temporal acortado durante verificación')
                    h.update(b); chunk.update(b); offset+=n
                    self.progress(e,'Verificando temporal NAS',offset,started)
                if chunk.digest()!=sha: bad.append(i)
            if offset!=e.size or signature(os.fstat(f.fileno()))!=before:
                raise Changed('El temporal cambió durante verificación')
        return h.hexdigest(),bad

    def _repair_partial(self,e,src,part,expected,bad):
        """Rewrite only damaged 64 MiB extents, never a published file."""
        started=time.monotonic(); repaired=0
        work=Entry(e.rel,sum(min(FLUSH,e.size-i*FLUSH) for i in bad),e.mtime)
        self.progress(work,'Reparando bloques',0,started)
        with io.partial_writer(part) as out:
            if os.fstat(out.fileno()).st_size!=e.size: raise Changed('El temporal cambió antes de reparar')
            for i in bad:
                self.check(); offset=i*FLUSH; end=min(e.size,offset+FLUSH)
                src.seek(offset); out.seek(offset); chunk=hashlib.sha256()
                while offset<end:
                    self.check(); n=min(self.block,end-offset); b=read_exact(src,n)
                    if len(b)!=n: raise Changed('Origen acortado durante reparación')
                    chunk.update(b); write_all(out,b); offset+=n; repaired+=n
                    self.progress(work,'Reparando bloques',repaired,started)
                if chunk.digest()!=expected[i]: raise Changed('Origen modificado durante reparación')
                flush(out)

    def copy_file(self,e,src,final,source_sha=None):
        part=self.store.parts/(key(e.rel)+'.part'); journal_path=part.with_suffix('.checkpoints')
        io.check_components(part); io.check_components(journal_path)
        ensure_dir(final.parent); no_link_file(part); no_link_file(journal_path)
        h=hashlib.sha256(); expected=[]; offset=0; src.seek(0)
        # A recorded extent is a durable hint only. Re-hash the actual source
        # on every resume, then independently read back ALL NAS bytes.
        phase=None; started=0.; initial=0
        def report(name,n,begin=None):
            nonlocal phase,started,initial
            if name!=phase:
                phase=name; started=time.monotonic(); initial=n if begin is None else begin
                self.progress(e,name,initial,started,initial)
            if n!=initial: self.progress(e,name,n,started,initial)
        with io.partial_writer(part) as out, io.partial_writer(journal_path) as jf:
            plen=os.fstat(out.fileno()).st_size
            j=Journal(jf,e.size,e.mtime,FLUSH,plen)
            if shutil.disk_usage(self.store.dest).free<max(0,e.size-plen): raise OSError('Espacio insuficiente en NAS')
            if plen>e.size: self.check(); out.truncate(e.size); plen=e.size; flush(out)
            # Save the initial set of hints; the last checkpoint is read back
            # before copying a suffix. Complete partials go straight to full verification.
            last_hint=len(j.records)-1
            try:
                while offset<e.size:
                    self.check(); i=len(expected); end=min(e.size,offset+FLUSH); begin=offset
                    hint=j.records[i] if i<len(j.records) else None
                    chunk=hashlib.sha256()
                    if hint is not None:
                        # Stream the actual source; no NAS data read for valid old hints.
                        while offset<end:
                            self.check(); n=min(self.block,end-offset); b=read_exact(src,n)
                            if len(b)!=n: raise Changed('Origen acortado durante reanudación')
                            h.update(b); chunk.update(b); offset+=n
                            report('Comprobando checkpoints',offset,begin)
                        sha=chunk.digest()
                        if sha==hint and i==last_hint and plen<e.size:
                            out.seek(begin); remote=hashlib.sha256(); remaining=end-begin
                            report('Comprobando último checkpoint NAS',begin,begin)
                            while remaining:
                                self.check(); n=min(self.block,remaining); b=read_exact(out,n)
                                if len(b)!=n: raise Changed('Temporal acortado durante reanudación')
                                remote.update(b); remaining-=n
                                report('Comprobando último checkpoint NAS',end-remaining)
                            if remote.digest()!=sha: hint=None
                        if sha!=hint:
                            # Stale/invalid hint: compare only this extent, repair differences.
                            pos=begin; src.seek(begin); confirm=hashlib.sha256()
                            while pos<end:
                                self.check(); n=min(self.block,end-pos); b=read_exact(src,n)
                                if len(b)!=n: raise Changed('Origen acortado durante reanudación')
                                confirm.update(b); out.seek(pos); saved=read_exact(out,n)
                                if saved!=b:
                                    report('Copiando',pos,pos); self.check()
                                    out.seek(pos); write_all(out,b)
                                    report('Copiando',pos+n)
                                else: report('Comprobando parcial',pos+n,pos)
                                pos+=n
                            if confirm.digest()!=sha: raise Changed('Origen modificado durante reanudación')
                    else:
                        while offset<end:
                            self.check(); n=min(self.block,end-offset); b=read_exact(src,n)
                            if len(b)!=n: raise Changed('Origen acortado durante copia')
                            saved=b''
                            if offset<plen:
                                out.seek(offset); saved=read_exact(out,min(n,plen-offset))
                            if saved!=b:
                                report('Copiando',offset,offset); self.check()
                                out.seek(offset); write_all(out,b)
                                report('Copiando',offset+n)
                            else: report('Comprobando parcial',offset+n,offset)
                            h.update(b); chunk.update(b); offset+=n
                        sha=chunk.digest()
                    self.check(); j.commit(i,sha,out); expected.append(sha)
                self.progress(e,'Guardando temporal',offset,time.monotonic(),offset)
            except BaseException:
                # Preserve the original exception (including a disconnect).
                # Never attempt a second flush on a handle known to have failed.
                raise
            else: flush(out)
        if signature(os.fstat(src.fileno()))!=e.sig: raise Changed('El origen cambió durante copia')
        sha=h.hexdigest()
        if source_sha is not None and source_sha!=sha: raise Changed('Contenido del origen modificado')
        actual,bad=self._verify_partial(e,part,expected)
        if bad:
            self.check(); self._repair_partial(e,src,part,expected,bad)
            actual,bad=self._verify_partial(e,part,expected)
        if bad or actual!=sha: raise Changed('Verificación SHA-256 fallida; se conserva parcial para reparar')
        if signature(os.fstat(src.fileno()))!=e.sig: raise Changed('El origen cambió durante verificación')
        self.check(); self.lease.check(force=True)
        self.progress(e,'Publicando copia',e.size,time.monotonic(),e.size)
        os.utime(part,ns=(e.mtime,e.mtime))
        io.check_components(final); self.lease.check(force=True); io.publish_no_replace(part,final)
        try: journal_path.unlink(missing_ok=True)
        except OSError: LOG.warning('No se pudo retirar el checkpoint de %s',e.rel)
        return sha
    def process(self,e):
        p=self.source.joinpath(*safe_relative(e.rel).parts); final=self.store.dest.joinpath(*safe_relative(e.rel).parts)
        io.check_components(p); io.check_components(final); self.check()
        e.state='En curso'; self.progress(e,'Abriendo origen',0,time.monotonic())
        if io.WINDOWS:
            info=io.volume_info(self.source.anchor)
            if info['id']!=self.profile.volume_id or (self.required_hardware and info.get('hardware_id')!=self.required_hardware): raise Changed('Se ha cambiado el disco de origen')
        with io.stable_reader(p) as src:
            io.check_source_handle(src,self.profile.volume_id)
            if signature(os.fstat(src.fileno()))!=e.sig: raise Changed('El origen cambió desde el escaneo')
            sha=None; conflict=False; record=self.store.get(e.rel)
            executor=ActionExecutor(self)
            # Always check the primary first. A cached conflict version may
            # now need promotion under a different shared policy.
            if no_link_file(final):
                ok,sha=self.verify_existing(e,src,final,sha)
                if ok:
                    self.check(); self.lease.check(force=True); self.store.save(e,final,sha,before_replace=lambda:self.lease.check(force=True)); e.state='Verificado'; self.action_rows.pop(e.rel.casefold(),None); return
                conflict=True
                if sha is None: raise Changed('No se pudo identificar el nuevo contenido')
                row=executor.decision('modified',e.rel,record,e.sig)
                self.action_rows[e.rel.casefold()]=row
                action=row['action']; manual=row['editable']
                if action=='pending': e.state='Conflicto pendiente'; e.detail='Pendiente de decisión'; return
                if action=='keep': e.state='Conflicto conservado'; e.detail='Decisión manual'; self.action_rows.pop(e.rel.casefold(),None); return
                if action=='replace' and record is None:
                    e.state='Conflicto pendiente'; e.detail='Destino sin manifiesto; no se sobrescribe'; row.update(state='blocked',error=e.detail); return
                if action=='replace' and not self.reconciliation.get('complete'):
                    e.state='Conflicto pendiente'; e.detail='Se requiere un escaneo completo'; return
                variant=self.store.conflicts/key(e.rel)/sha/Path(e.rel).name
                io.check_components(variant)
                if no_link_file(variant):
                    ok,sha=self.verify_existing(e,src,variant,sha)
                    if not ok: raise OSError('La copia de conflicto existente no coincide; intervención manual necesaria')
                else: sha=self.copy_file(e,src,variant,sha)
                self.check(); self.lease.check(force=True)
                if signature(os.fstat(src.fileno()))!=e.sig: raise Changed('El origen cambió')
                if action=='replace':
                    try: executor.replace(e,record,variant,sha)
                    except MoveBlocked as ex:
                        row.update(state='blocked',error=str(ex)); e.state='Conflicto pendiente'; e.detail=str(ex); return
                    e.state='Verificado'; e.detail=''; self.action_rows.pop(e.rel.casefold(),None); return
                record=self.store.save(e,variant,sha,True,before_replace=lambda:self.lease.check(force=True))
                e.state='Conflicto respaldado'; e.detail=str(variant); self._record_conflict_result(e,record,action,manual); return
            sha=self.copy_file(e,src,final,sha)
            self.progress(e,'Registrando verificación',e.size,time.monotonic(),e.size)
            self.lease.check(force=True); self.store.save(e,final,sha,before_replace=lambda:self.lease.check(force=True))
            e.state='Verificado'; e.detail=''; self.action_rows.pop(e.rel.casefold(),None)
    def read_project_marker(self,path):
        for attempt in range(3):
            self.check(); self.profile.check_destination(); io.check_components(path)
            if self.lease:self.lease.check(force=True)
            try:
                value=read_json(path)
                if value is None and attempt:raise OSError('No se pudo confirmar project.json tras un error transitorio')
                return value
            except OSError as ex:
                if ex.errno not in (errno.EINVAL,errno.EBADF) or attempt==2: raise
                LOG.warning('Lectura transitoria de project.json; reintentando con un descriptor nuevo: %s',ex)
                self.stop.wait(.1*(attempt+1))

    def request_waiting(self,known=()):
        obs=self._observe('request-inbox',self.store.meta/'requests'/'inbox',lambda:project_requests.pending(self.store),REQUEST_INTERVAL,8)
        return not obs.error and any(p.stem not in known for p in (obs.value or []))

    @diag.engine_span("writer.cycle")
    def cycle(self):
        if self.stop.is_set(): return
        # Probe the local volume before any network I/O; it is only a candidate
        # until the shared identity has been checked under the existing protocol.
        try:
            candidate=self.profile.resolve(self.required_hardware) if self.required_hardware else self.profile.resolve()
            if candidate is not None and candidate!=self.source:
                self.phase='Conectando con NAS'; self.message=f'Volumen local detectado: {candidate}. Comprobando identidad compartida.'; self.update(force=True,shared=False)
        except (OSError,ValueError): pass
        if not self.last_snapshot and not self.last_remote:
            self.phase='Conectando con NAS'; self.message='Comprobando disponibilidad e identidad del respaldo'; self.update(force=True,shared=False)
        try:
            self.profile.check_destination()
            if not diag.call("path.is_dir",str(self.store.dest.parent),self.store.dest.parent.is_dir): self.idle('Esperando NAS','El directorio de red no está disponible.',remote=False); return
            self.store.refresh_meta()
            # Read the shared physical fingerprint before taking any write action.
            disk_path=self.store.meta/'disk.json'
            io.check_components(disk_path)
            disk=read_json(disk_path,{})
            if disk is not None and not isinstance(disk,dict): raise ValueError('Identidad del disco compartida no válida')
            self.required_hardware=(disk or {}).get('hardware_id','') or self.profile.hardware_id
            if self.required_hardware and (len(self.required_hardware)!=64 or any(c not in '0123456789abcdef' for c in self.required_hardware)): raise ValueError('Identidad física compartida no válida')
            self.source=self.profile.resolve(self.required_hardware) if self.required_hardware else self.profile.resolve()
            if str(self.source)!=self._last_source:
                self.seen.clear(); self.store.catalog=None; self.discovery=None; self._merged_at=0.; self._last_source=str(self.source); self.last_scan=0.; self.directories=set(); self.excluded.clear(); self.reconciliation={}; self.action_rows={}; self._move_digests.clear(); self._needs_reconciliation=False
            if self.paused.is_set(): self.seen.clear(); self.idle('Pausado','Pausa manual. No se iniciarán transferencias.'); return
            if self.source is None: self.observe_without_disk(); return
            src=self.source.resolve(); dst=diag.call("path.resolve",str(self.profile.destination),self.profile.destination.resolve)
            if not diag.call("path.is_dir",str(self.store.dest.parent),self.store.dest.parent.is_dir): self.idle('Esperando NAS','El directorio de red no está disponible.'); return
            if dst==src or src in dst.parents or dst in src.parents: raise ValueError('Origen y destino se solapan')
            self.store.prepare()
            with exclusive_project(self.store.meta/'lock') as lock:
                self.lease=Lease(lock,self.store.meta/'lock')
                try:
                    self.lease.check(force=True)
                    self.profile.check_destination()
                    self.session=uuid.uuid4().hex; self.last_shared=0.; self._inventory_publish_error=''; self.finalized_requests.clear(); self.published_requests.clear(); self.released_requests.clear()
                    historical=self._remote_cache.get('inventory') or (self.last_snapshot if self.last_snapshot.get('source_inventory_complete') else None)
                    self._reset_remote()
                    marker=self.store.meta/'project.json'; saved=self.read_project_marker(marker)
                    if saved is None: atomic_json(marker,self.profile.identity)
                    elif not identity_matches(self.profile.identity,saved): raise ValueError('El destino ya está asociado a otro disco/carpeta. No se sobrescribirá.')
                    policy=load_policy(self.store.meta,saved or self.profile.identity,self.profile.identity)
                    revision=policy_revision(saved or self.profile.identity)
                    if policy!=self.policy or revision!=self.policy_revision:
                        self.policy=policy; self.policy_revision=revision; self.discovery=None; self.seen.clear(); self._move_digests.clear()
                    disk=read_json(disk_path,{})
                    bound=(disk or {}).get('hardware_id','')
                    if bound and bound!=self.required_hardware: raise ValueError('Ha cambiado la identidad compartida del disco; se volverá a detectar')
                    if self.required_hardware and not bound: atomic_json(disk_path,{'hardware_id':self.required_hardware})
                    if historical: self.request_confirmations.update(historical.get('request_confirmations',{}))
                    self._scan_previous=historical
                    self._published_inventory_time=(historical or {}).get('inventory_time',(historical or {}).get('time',0))
                    # No status.json read on the writer's critical path. Keep the
                    # existing shared inventory untouched until reconciliation succeeds.
                    self._reconciling=True
                    self.phase='Escaneando'; self.message='Cargando manifiestos de la NAS'; self.current={}; self.scan_count=0; self.scan_started=time.monotonic()
                    # A different (even older) client may have written while the
                    # lock was released, regardless of its telemetry. Read once
                    # per reconciliation, never trust a previous session's cache.
                    self.update(force=True,shared=False)
                    with self.heartbeat():
                        manifest_count=0
                        def manifest_progress():
                            nonlocal manifest_count
                            self.scan_check(); manifest_count+=1
                            self.message=f'Cargando manifiestos NAS · {manifest_count} examinados'; self.update()
                        def retry_catalog_read():
                            self.profile.check_destination(); self.lease.check(force=True)
                        with diag.span("catalog.load",str(self.store.records)):
                            self.store.load_catalog(manifest_progress,retry_catalog_read)
                        MoveExecutor(self).recover()
                        ActionExecutor(self).recover()
                        self.wake_reconciliation.clear()
                        with diag.span("requests.consume",str(self.store.meta)):
                            requests=project_requests.consume(self)
                        self._processed_request_ids={r['id'] for r in requests}
                        if requests:
                            for result in requests:
                                LOG.info("Solicitud %s: %s",result["id"],result["message"])
                            # Policy requests become effective before this full scan.
                            marker=read_json(self.store.meta/'project.json')
                            policy=load_policy(self.store.meta,marker,self.profile.identity)
                            revision=policy_revision(marker)
                            if policy!=self.policy or revision!=self.policy_revision:
                                self.policy=policy; self.policy_revision=revision; self.discovery=None; self.seen.clear(); self._move_digests.clear()
                        if self.audit.is_set(): self.audit.clear(); self.audit_mode=True
                        self.message='Buscando archivos nuevos o modificados'; self.update(force=True); self.scan()
                        self._execute_moves()
                        self._apply_policies()
                        self.scan_duration=time.monotonic()-self.scan_started; self.scan_started=0.; self._scan_previous=None; self._reconciling=False
                        LOG.info('Escaneo %s: %s archivos en %.2f s',self.profile.name,self.scan_count,self.scan_duration)
                        project_requests.reconcile_receipts(self,requests)
                        self.phase='Preparado'; self.message='Procesando cola de archivos'; self.update(force=True,publish=True)
                        self.drain_queue(requests)
                        if not self._needs_reconciliation: project_requests.reconcile_receipts(self,requests)
                        # Manual review is a stable idle state, unlike pending
                        # I/O. Inbox polling never implies a full NAS scan.
                        snap=self.snapshot()
                        manual=any(row.get('editable') and row.get('state')=='pending' for row in self.action_rows.values())
                        actionable=any(e.state not in DONE and e.state not in ('Conflicto pendiente','Conflicto conservado') for e in self.entries)
                        retryable=any(row.get('state')=='blocked' for row in self.action_rows.values())
                        if actionable or retryable or self.scan_errors or not snap.get('source_inventory_complete'):
                            self.phase='Pendientes / esperando'; self.message='Se volverán a comprobar automáticamente los pendientes y errores'
                        elif manual:
                            self.phase='Conflictos pendientes'; self.message='Hay decisiones pendientes; se comprobarán nuevas solicitudes'
                        elif snap.get('conflicts'):
                            self.phase='Discrepancias registradas'; self.message='Hay discrepancias registradas; revisa Avisos y errores'
                        else:
                            self.phase='Al día'; self.message='No quedan operaciones pendientes para las políticas actuales'

                    self.lease.check(force=True); self.update(force=True,publish=True)
                    if not self._inventory_publish_error: project_requests.release_published(self)
                except Interrupted:
                    self.phase='Pausado' if self.paused.is_set() else 'Interrumpido'
                    self.message='El parcial se conserva para continuar.'; self.current={}; self.scan_started=0.; self.lease.check(force=True); self.update(force=True,publish=True)
                    if self._reconciling and not self.lease.lost:
                        # Only a terminal heartbeat; never replace the previous complete inventory.
                        try: self._write_telemetry(self.store.activity,{**self._activity,'time':time.time(),'inventory_time':self._published_inventory_time})
                        except OSError as ex: LOG.warning('No se pudo publicar interrupción: %s',ex)
                    raise
                except (OSError,ValueError,TypeError):
                    self.lease.lost=True; raise
                finally: self.lease=None
        except ProjectBusy as ex:
            self._writer_blocked_until=time.monotonic()+10
            self.store.catalog=None
            LOG.info('Bloqueo de respaldo ocupado (%s): %s',self.profile.name,ex)
            self.idle('Esperando bloqueo de la NAS','Bloqueo SMB ocupado; reintentando.',lock_busy=True)
        except Interrupted:
            self.idle('Pausado' if self.paused.is_set() else 'Deteniendo','El parcial se conserva para continuar.',remote=False)
        except (OSError,ValueError,TypeError) as ex:
            self.store.catalog=None
            LOG.warning('Ciclo %s: %s',self.profile.name,ex,exc_info=True)
            if getattr(ex,'winerror',None)==1219:
                self.idle('Conflicto de credenciales SMB','Windows detecta credenciales incompatibles (1219). Revisa las credenciales de la NAS; se reintentará sin borrar ningún parcial.',remote=False)
            else: self.idle('Esperando / error',str(ex),remote=False)
        finally: self.scan_started=0.; self._scan_previous=None; self._reconciling=False
    def merge_discovery(self):
        """Use complete local observations to extend the current queue. Never
        infer a verified copy from discovery. Full NAS reconciliation still
        runs on lease acquisition and periodically when the queue drains."""
        d=self.discovery
        if not d or d[0]!=str(self.source) or d[1]<=max(self.last_scan,self._merged_at): return False
        self._merged_at=d[1]
        known={e.rel.casefold():e for e in self.entries}
        changed={k:(e.rel,e.sig) for k,e in known.items()}!={k:(e.rel,e.sig) for k,e in d[2].items()}
        if any(k in known and known[k].rel!=e.rel for k,e in d[2].items()):
            self._needs_reconciliation=True; return False
        if changed and (self.policy.bckignore or self.policy.respect_gitignore or self.policy.modified!='keep_both' or self.policy.deleted!='ask' or self.action_rows):
            self._needs_reconciliation=True; return False
        if changed and self.policy.detect_moves:
            missing_sizes={record_size(r) for k,r in (self.store.catalog or {}).items() if k not in d[2]}
            if any(e.size in missing_sizes and (k not in known or known[k].sig!=e.sig or known[k].state not in DONE) for k,e in d[2].items()):
                self._needs_reconciliation=True
        if changed:
            self.reconciliation={'complete':False}
        now=time.monotonic()
        for k,observation in d[2].items():
            previous=known.get(k)
            if previous is None or previous.sig!=observation.sig:
                known[k]=Entry(observation.rel,observation.size,observation.mtime)
                self.seen[k]=(observation.sig,now)
        # Discovery never authorizes deletes. Do not retain absent local items
        # in the queue; their NAS records remain in the catalog and history.
        for k in known.keys()-d[2].keys(): self.seen.pop(k,None)
        self.entries=[e for k,e in known.items() if k in d[2]]
        return True
    def promote_stable(self):
        now=time.monotonic()
        for e in self.entries:
            if e.state!='Esperando estabilidad': continue
            k=e.rel.casefold(); old=self.seen.get(k)
            if not old or old[0]!=e.sig:
                self.seen[k]=(e.sig,now); continue
            if now-old[1]>=self.profile.stability_seconds:
                retry=self.retries.get(k)
                if retry and retry[0]==e.sig and now<retry[2]: continue
                e.state='Pendiente'; e.detail=''
    @diag.engine_span("writer.drain_queue")
    def drain_queue(self,requests=()):
        queue=deque(); configured=None
        next_refresh=0.; idle_since=None; next_requests=0.; known={r['id'] for r in requests}
        while not self.finish_file.is_set():
            self.check()
            now=time.monotonic()
            if now>=next_requests:
                next_requests=now+2
                project_requests.release_published(self)
                if self.wake_reconciliation.is_set() or self.request_waiting(known):
                    self._needs_reconciliation=True; break
            priorities=self.profile.folder_priorities
            if now>=next_refresh or not queue or configured!=priorities:
                self.merge_discovery()
                if self._needs_reconciliation: break
                self.promote_stable()
                queue=deque(queue_order(self.entries,self.directories,priorities))
                configured=priorities
                next_refresh=now+2
            if not queue:
                # While running, allow a bounded local stability wait instead of
                # rescanning the entire NAS. Direct cycle() remains one batch.
                if not self._running or not any(e.state=='Esperando estabilidad' for e in self.entries): break
                if idle_since is None: idle_since=now
                if now-idle_since>=min(35,self.profile.stability_seconds+2): break
                self.phase='Esperando estabilidad'; self.message='Esperando cambios estables del origen, sin reescanear la NAS'; self.update()
                self.stop.wait(.5); continue
            idle_since=None
            e=queue.popleft()
            if e.state!='Pendiente': continue
            self.check()
            try: self.process(e); self.audit_pending.discard(e.rel.casefold()); self.retries.pop(e.rel.casefold(),None)
            except io.BusyFile: e.state='En uso / esperando'; e.detail='Otro proceso tiene abierto el archivo para escritura o acceso incompatible'; self.seen.pop(e.rel.casefold(),None)
            except Changed as ex: e.state='Esperando estabilidad'; e.detail=str(ex); self.seen.pop(e.rel.casefold(),None)
            except Interrupted: e.state='Pendiente'; raise
            except (OSError,ValueError,TypeError) as ex:
                e.state='Error'; e.detail=str(ex); k=e.rel.casefold(); old=self.retries.get(k); attempts=old[1]+1 if old and old[0]==e.sig else 1; self.retries[k]=(e.sig,attempts,time.monotonic()+min(300,5*2**min(attempts,6)),str(ex)); LOG.warning('%s: %s',e.rel,ex,exc_info=True)
                if isinstance(ex,OSError):
                    self.lease.lost=True
                    raise
                self.lease.check(force=True)
            finally: self.current={}
            if requests and not self._needs_reconciliation:
                before=set(self.finalized_requests); project_requests.reconcile_receipts(self,requests)
                if self.finalized_requests!=before: self.update(force=True,publish=True)
            self.phase='Preparado'; self.message='Procesando cola de archivos'; self.update(force=True)
    def probe_local(self):
        """Advisory only: NAS identity must still be checked by the writer."""
        try:
            candidate=self.profile.resolve(self.required_hardware) if self.required_hardware else self.profile.resolve()
            self.local_probe=(time.monotonic(),candidate,'')
        except (OSError,ValueError) as ex:
            self.local_probe=(time.monotonic(),None,str(ex))
        return self.local_probe[1]
    @diag.engine_span("source.discovery")
    def discover(self):
        """Independent local device probe and read-only source discovery."""
        while not self.stop.is_set() and not self.finish_file.is_set():
            candidate=self.probe_local(); root=self.source
            if candidate!=root: root=None
            if root is not None and not self.paused.is_set():
                try:
                    if io.WINDOWS:
                        info=io.volume_info(root.anchor)
                        if info['id']!=self.profile.volume_id or (self.required_hardware and info.get('hardware_id')!=self.required_hardware): raise OSError('Disco cambiado')
                    entries={}; started=time.time(); valid=True; policy=self.policy
                    rules=IgnoreRules(policy.bckignore,policy.respect_gitignore)
                    def walk_error(exc): raise exc
                    for base,dirs,files in os.walk(root,followlinks=False,onerror=walk_error):
                        if self.stop.is_set() or self.finish_file.is_set(): return
                        if self.paused.is_set(): valid=False; break
                        b=Path(base)
                        rules.enter(b.relative_to(root).as_posix() if b!=root else "",b)
                        dirs[:]=[d for d in dirs if d.casefold() not in RESERVED_META and not io.is_link(b/d)]
                        for name in files:
                            p=b/name
                            try:
                                if name.casefold() in RESERVED_META or io.is_link(p): continue
                                rel=p.relative_to(root).as_posix(); safe_relative(rel); st=p.stat(follow_symlinks=False)
                                if rules.decide(rel).excluded: continue
                                if stat.S_ISREG(st.st_mode):
                                    k=rel.casefold()
                                    if k in entries: valid=False
                                    else: entries[k]=Entry(rel,st.st_size,st.st_mtime_ns)
                            except (OSError,ValueError): valid=False
                    if valid and policy is self.policy and root==self.source and root.is_dir() and not self.paused.is_set(): self.discovery=(str(root),started,entries)
                except (OSError,ValueError): pass
            self.wake_discovery.wait(DISCOVERY_INTERVAL if root is not None else 2); self.wake_discovery.clear()
    @diag.engine_span("engine.run")
    def run(self):
        self._running=True
        scanner=threading.Thread(target=self.discover,daemon=True); scanner.start()
        while not self.stop.is_set() and not self.finish_file.is_set():
            try:
                # With no known local disk, poll the NAS immediately even if
                # hardware enumeration is blocked. A writer still revalidates
                # the physical disk and shared identity in cycle().
                probe=self.local_probe
                if probe and probe[1] is None and self.source is not None:
                    self.source=None; self._last_source=None; self.seen.clear(); self.discovery=None; self.store.catalog=None
                    self.last_scan=0.; self._merged_at=0.; self.directories=set()
                if self.paused.is_set() or not probe or probe[1] is None or time.monotonic()<self._writer_blocked_until:
                    self.observe_without_disk()
                else:
                    self.wake_reconciliation.clear(); self.cycle()
            except Exception as ex:
                LOG.exception('Error inesperado en %s',self.profile.name); self.idle('Error',str(ex),remote=False)
            # If the inventory is settled, let independent discovery wake a new
            # reconciliation only for actual changes; still audit NAS metadata periodically.
            if self.source is not None and not self.last_remote and not self.paused.is_set() and self.phase in ('Al día','Conflictos pendientes','Discrepancias registradas'):
                until=time.monotonic()+RECONCILE_INTERVAL
                known_requests=set(self._processed_request_ids)|set(self.finalized_requests)|set(self.released_requests)
                while time.monotonic()<until and not self.stop.is_set() and not self.finish_file.is_set():
                    if self.paused.is_set() or self.audit.is_set() or self.wake_reconciliation.is_set() or self.request_waiting(known_requests): break
                    d=self.discovery
                    if d and d[0]==str(self.source) and d[1]>self.last_scan:
                        known={e.rel.casefold():e.sig for e in self.entries}
                        if known!={k:e.sig for k,e in d[2].items()}: break
                    probe=self.local_probe
                    if probe and probe[1]!=self.source: break
                    self.wake_reconciliation.wait(1)
            elif self.source is None or self.paused.is_set() or self.last_remote or time.monotonic()<self._writer_blocked_until:self.stop.wait(1)
            else:self.wake_reconciliation.wait(DISCOVERY_INTERVAL)
