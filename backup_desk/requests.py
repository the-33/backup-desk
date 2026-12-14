"""Shared, immutable UI requests. Only the engine holding a lease consumes them.

Submitting a request never grants permission to mutate backed-up files. The
writer still validates the current policy, source and manifest on reconciliation.
"""
from dataclasses import asdict
import json, time, uuid
from . import platform_io as io
from . import io_diag as diag
from .config import atomic_json, read_json
from .policy import Policy, load_policy, policy_revision, save_policy, identity_matches
from .actions import allowed, submit_decision
from .moves import relative_path, sync_dir
from .reconciliation import valid_hash

MAX_DECISIONS=100000
MAX_REQUEST_BYTES=64*1024*1024


def current_policy(profile):
    from .engine import Store, read_telemetry
    profile.check_destination(); store=Store(profile.destination); store.refresh_meta()
    if not store.dest.parent.is_dir(): raise OSError('El almacenamiento no está disponible')
    marker_path=store.meta/'project.json'; io.check_components(marker_path)
    marker=read_telemetry(marker_path)
    if marker is None: return Policy(), 'legacy', False
    return load_policy(store.meta,marker,profile.identity), policy_revision(marker), True


def initialize_policy(profile, policy):
    """For a new profile only. Never replace another project's policy."""
    from .engine import Store, Lease, exclusive_project
    policy.validate(); profile.check_destination()
    if policy==Policy(): return
    source=profile.resolve()
    if source is None: raise ValueError('Conecta el origen para inicializar la política')
    src=source.resolve(); dst=profile.destination.resolve()
    if src==dst or src in dst.parents or dst in src.parents: raise ValueError('Origen y destino se solapan')
    store=Store(profile.destination); store.refresh_meta(); store.prepare()
    with exclusive_project(store.meta/'lock') as lock:
        lease=Lease(lock)
        def check(): profile.check_destination(); lease.check(force=True)
        check(); marker_path=store.meta/'project.json'; marker=read_json(marker_path)
        if marker is not None:
            if load_policy(store.meta,marker,profile.identity)!=policy:
                raise ValueError('El respaldo ya tiene una política. Ábrelo y edita su configuración compartida.')
            return
        atomic_json(marker_path,profile.identity,before_replace=check)
        save_policy(store.meta,profile.identity,policy,check,Policy(),expected_revision='legacy')


def _decision_rows(rows):
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_DECISIONS: raise ValueError('Cantidad de decisiones no válida')
    seen=set(); result=[]
    for row in rows:
        if not isinstance(row,dict): raise ValueError('Decisión no válida')
        rel=row.get('rel'); kind=row.get('kind'); action=row.get('action'); tok=row.get('token')
        if not isinstance(rel,str) or not row.get('editable') or action not in allowed(kind) or not valid_hash(tok): raise ValueError('Decisión no válida')
        relative_path(rel)
        if rel.casefold() in seen: raise ValueError('Ruta de decisión duplicada')
        seen.add(rel.casefold()); result.append({k:row[k] for k in ('rel','kind','action','token','revision','editable')})
    return result


def _enqueue(profile, kind, payload, expected_revision):
    from .engine import Store, ensure_dir, read_telemetry
    profile.check_destination(); store=Store(profile.destination); store.refresh_meta()
    marker_path=store.meta/'project.json'; io.check_components(marker_path)
    marker=read_telemetry(marker_path)
    policy=load_policy(store.meta,marker,profile.identity)
    if policy_revision(marker)!=expected_revision: raise ValueError('La política ha cambiado. Vuelve a abrir la configuración o actualiza el inventario.')
    if kind=='policy':
        payload=asdict(Policy(**payload).validate())
    elif kind=='decisions':
        payload=_decision_rows(payload)
        for row in payload:
            if row['revision']!=expected_revision or getattr(policy,row['kind'])!='ask': raise ValueError('La política ya no permite esta decisión')
    else: raise ValueError('Solicitud desconocida')
    ident=uuid.uuid4().hex; directory=store.meta/'requests'/'inbox'; ensure_dir(directory)
    request={'schema':1,'id':ident,'identity':profile.identity,'kind':kind,'payload':payload,'revision':expected_revision,'created':time.time()}
    if len(json.dumps(request,ensure_ascii=False,separators=(',',':')).encode('utf-8'))>MAX_REQUEST_BYTES: raise ValueError('Solicitud demasiado grande; divide las decisiones en varios grupos')
    path=directory/(ident+'.json'); io.check_components(path)
    # Unique name and atomic publication: no shared mutable queue or competing writes.
    atomic_json(path,request,before_replace=profile.check_destination); sync_dir(directory)
    return ident


def enqueue(profile, kind, payload, expected_revision):
    from .engine import Store, ensure_dir, exclusive_project, ProjectBusy, read_telemetry
    profile.check_destination(); store=Store(profile.destination); store.refresh_meta()
    root=store.meta/'requests'; ensure_dir(root)
    lock=root/'submit.lock'; io.check_components(lock)
    try:
        with exclusive_project(lock):
            if pending(store): raise ValueError('Hay una solicitud compartida pendiente de reconciliación.')
            if kind=='decisions':
                # Reject an obsolete observer snapshot before writing an intent.
                snap=read_telemetry(store.snapshot)
                if not isinstance(snap,dict) or ('identity' in snap and snap['identity']!=profile.identity) or not snap.get('source_inventory_complete') or snap.get('inventory_reconciling') or snap.get('policy_revision')!=expected_revision:
                    raise ValueError('Inventario no confirmado; espera a que se sincronice.')
                current={(r.get('rel'),r.get('token'),r.get('revision')) for r in snap.get('conflict_rows',[]) if r.get('editable')}
                if any((r.get('rel'),r.get('token'),r.get('revision')) not in current for r in _decision_rows(payload)):
                    raise ValueError('El conflicto ya ha cambiado; espera al inventario actualizado.')
            return _enqueue(profile,kind,payload,expected_revision)
    except ProjectBusy as ex:
        raise ValueError('Otro equipo está enviando una solicitud; espera a la sincronización.') from ex


def pending(store):
    directory=store.meta/'requests'/'inbox'; io.check_components(directory)
    try:
        with diag.span("requests.listdir",str(directory)):
            paths=[p for p in directory.iterdir() if p.suffix=='.json']
    except FileNotFoundError: return []
    return sorted(p for p in paths if len(p.stem)==32 and all(c in '0123456789abcdef' for c in p.stem))


def consume(engine):
    """At a safe scan boundary, after recovery and before classifying files."""
    from .engine import ensure_dir
    store=engine.store; identity=engine.profile.identity
    def check(): engine.check(); engine.profile.check_destination(); engine.lease.check(force=True)
    results=[]
    for path in pending(store):
        check(); io.check_components(path)
        receipt=store.meta/'requests'/'results'/path.name; ensure_dir(receipt.parent); io.check_components(receipt)
        existing=read_json(receipt)
        if existing is not None:
            results.append(existing); continue
        req=None
        try:
            with io.stable_reader(path) as f: raw=f.read(MAX_REQUEST_BYTES+1)
            if len(raw)>MAX_REQUEST_BYTES: raise ValueError('Solicitud demasiado grande')
            req=json.loads(raw)
            if not isinstance(req,dict) or req.get('schema')!=1 or req.get('id')!=path.stem or req.get('identity')!=identity: raise ValueError('Solicitud incompatible')
            marker_path=store.meta/'project.json'; io.check_components(marker_path); marker=read_json(marker_path)
            policy=load_policy(store.meta,marker,identity); rev=policy_revision(marker)
            if req.get('kind')=='policy':
                desired=Policy(**req['payload']).validate()
                # The request ID becomes the committed policy revision. If the
                # marker changed but the receipt was interrupted, acknowledge
                # the already committed request rather than rejecting it.
                if rev==req['id'] and policy==desired:
                    pass
                else:
                    if req.get('revision')!=rev: raise ValueError('Política modificada desde que se envió la solicitud')
                    save_policy(store.meta,identity,desired,check,policy,expected_revision=rev,new_revision=req['id'])
                message='Política guardada; se reevaluarán los conflictos'
            elif req.get('kind')=='decisions':
                if req.get('revision')!=rev: raise ValueError('Política modificada desde que se envió la solicitud')
                rows=_decision_rows(req['payload'])
                # Validate all rows before storing any intents. A fresh scan
                # will still reject stale content tokens before execution.
                for row in rows:
                    if row['revision']!=rev or getattr(policy,row['kind'])!='ask': raise ValueError('Decisión incompatible con la política actual')
                for row in rows: submit_decision(store,identity,row,row['action'],check)
                message=f'{len(rows)} decisiones registradas; pendientes de revalidación'
            else: raise ValueError('Solicitud desconocida')
            ok=True
        except (ValueError,TypeError,KeyError) as ex:
            ok=False; message=str(ex)
        # I/O failures deliberately propagate: do not acknowledge an uncertain write.
        result={'id':path.stem,'ok':ok,'message':message,'time':time.time(),'stage':'registered','kind':req.get('kind') if isinstance(req,dict) else None}
        check(); atomic_json(receipt,result,before_replace=check); sync_dir(receipt.parent)
        results.append(result)
    return results


def result_for(profile,ident):
    from .engine import Store, read_telemetry
    if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident): raise ValueError('Identificador no válido')
    profile.check_destination(); store=Store(profile.destination); store.refresh_meta()
    marker_path=store.meta/'project.json'; io.check_components(marker_path)
    marker=read_telemetry(marker_path); load_policy(store.meta,marker,profile.identity)
    path=store.meta/'requests'/'results'/(ident+'.json')
    return read_telemetry(path)


def read_request(path, *, observer=False):
    if observer:
        io.check_telemetry_components(path)
        raw=io.read_shared_bytes(path,MAX_REQUEST_BYTES+1)
    else:
        io.check_components(path)
        with io.stable_reader(path) as f: raw=f.read(MAX_REQUEST_BYTES+1)
    if len(raw)>MAX_REQUEST_BYTES: raise ValueError('Solicitud demasiado grande')
    req=json.loads(raw)
    if not isinstance(req,dict) or req.get('schema')!=1 or req.get('id')!=path.stem:
        raise ValueError('Solicitud incompatible')
    return req


def active_requests(store, identity, paths=None):
    """Read immutable requests; absence is only authoritative on a successful read."""
    result=[]
    for path in pending(store) if paths is None else paths:
        try: req=read_request(path,observer=True)
        except FileNotFoundError: continue # completed between list and open
        if req.get('identity')!=identity: raise ValueError('Solicitud de otro respaldo')
        receipt=store.meta/'requests'/'results'/path.name
        from .engine import read_telemetry
        ack=read_telemetry(receipt) or {}
        result.append({'id':req['id'],'kind':req.get('kind'),'payload':req.get('payload'),
                       'revision':req.get('revision'),'stage':ack.get('stage','registered' if ack else 'queued'),
                       'message':ack.get('message','Solicitud enviada; esperando al escritor')})
    return result


def monitor(profile, ids=()):
    from .engine import Store, read_telemetry
    profile.check_destination(); store=Store(profile.destination); store.refresh_meta()
    paths=pending(store)
    if not paths and not ids:return {'active':[], 'receipts':{}}
    marker_path=store.meta/'project.json'
    marker=read_telemetry(marker_path)
    if not identity_matches(profile.identity,marker):raise ValueError('Identidad del respaldo sin confirmar')
    revision=policy_revision(marker)
    active=active_requests(store,profile.identity,paths)
    receipts={}
    for ident in ids:
        if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident): continue
        path=store.meta/'requests'/'results'/(ident+'.json')
        receipt=read_telemetry(path)
        if receipt is not None: receipts[ident]=receipt
    return {'active':active,'receipts':receipts,'revision':revision}


def reconcile_receipts(engine, results):
    """Registration is not execution. Final receipts follow a complete scan.
    A request stays in the inbox until the matching inventory is published.
    """
    if not engine.reconciliation.get('complete') or engine.scan_errors: return
    if not results:return
    store=engine.store
    not_deleted={e.rel.casefold() for e in engine.entries}|{p.casefold() for p in engine.excluded}
    def summary(receipt):return {k:receipt[k] for k in ('id','stage','ok','finished') if k in receipt}
    def check(): engine.check(); engine.profile.check_destination(); engine.lease.check(force=True)
    for receipt in results:
        ident=receipt['id']; path=store.meta/'requests'/'inbox'/(ident+'.json')
        if ident in engine.released_requests or ident in engine.finalized_requests:continue
        if not path.exists(): continue
        if receipt.get('stage')=='reconciled':
            engine.request_confirmations[ident]=summary(receipt); engine.finalized_requests.add(ident); continue
        req=read_request(path) if receipt.get('ok') else {}; blocked=[]; remaining=[]; obsolete=[]
        if receipt.get('ok') and req.get('kind')=='decisions':
            for wanted in req['payload']:
                current=engine.action_rows.get(wanted['rel'].casefold())
                if current is None:
                    if wanted['kind']=='deleted' and wanted['rel'].casefold() in not_deleted:
                        obsolete.append(wanted['rel'])
                    continue
                if current.get('token')!=wanted['token'] or current.get('revision')!=wanted['revision']:
                    obsolete.append(wanted['rel']); continue
                if current.get('state')=='blocked': blocked.append(wanted['rel'])
                else: remaining.append(wanted['rel'])
        if remaining: continue
        ok=bool(receipt.get('ok')) and not blocked and not obsolete
        message=(('Reconciliación confirmada por el motor' if ok else
                  f'Revisión necesaria: {len(blocked)} bloqueadas, {len(obsolete)} obsoletas. '+', '.join((blocked+obsolete)[:5])) if receipt.get('ok') else receipt['message'])
        final={**receipt,'stage':'reconciled','ok':ok,'message':message,'finished':time.time(),
               'accepted':bool(receipt.get('ok')),'blocked':blocked,'obsolete':obsolete}
        target=store.meta/'requests'/'results'/path.name; io.check_components(target)
        check(); atomic_json(target,final,before_replace=check); sync_dir(target.parent)
        receipt.update(final); engine.request_confirmations[ident]=summary(final); engine.finalized_requests.add(ident)
    # Keep a bounded advisory history; the durable receipts are not removed.
    while len(engine.request_confirmations)>128:
        engine.request_confirmations.pop(next(iter(engine.request_confirmations)))


def release_published(engine):
    """Only the writer removes acknowledged inbox entries, after publication."""
    for ident in list(engine.published_requests):
        if ident not in engine.finalized_requests: continue
        path=engine.store.meta/'requests'/'inbox'/(ident+'.json'); io.check_components(path)
        if path.exists():
            engine.check(); engine.profile.check_destination(); engine.lease.check(force=True)
            path.unlink(missing_ok=True); sync_dir(path.parent)
        engine.published_requests.discard(ident); engine.finalized_requests.discard(ident); engine.released_requests.add(ident)


def confirmed_in_inventory(snapshot, receipt, request=None, current_revision=None):
    if not receipt or receipt.get('stage')!='reconciled': return False
    if not snapshot.get('source_inventory_complete') or snapshot.get('inventory_reconciling'): return False
    if snapshot.get('shared') and not snapshot.get('inventory_read_ok'): return False
    ident=receipt.get('id')
    if ident in snapshot.get('request_confirmations',{}): return True
    # The advisory history is bounded. An already finalized receipt can also
    # be reconciled against a later complete inventory after a client restart.
    # Call only after a successful inbox read has established its absence.
    if not request or current_revision is None or snapshot.get('policy_revision')!=current_revision:return False
    if request.get('kind')=='policy':return True # marker and complete inventory agree after publication
    if not receipt.get('accepted',True):return True # rejected, not executed
    if request.get('kind')=='decisions':
        rows={(r.get('rel'),r.get('token'),r.get('revision')):r for r in snapshot.get('conflict_rows',[])}
        return all((r.get('rel'),r.get('token'),r.get('revision')) not in rows or
                   (r.get('rel') in receipt.get('blocked',[]) and rows[(r.get('rel'),r.get('token'),r.get('revision'))].get('state')=='blocked')
                   for r in request.get('payload',[]))
    return False


def overlay_conflicts(rows, requests):
    """Display requested actions without granting any new authorization."""
    decisions={}; policy=None
    for req in requests:
        stage=req.get('stage','queued')
        if req.get('kind')=='policy':policy=req
        elif req.get('kind')=='decisions':
            for row in req.get('payload') or []:
                decisions[(row.get('rel'),row.get('token'),row.get('revision'))]=(row,stage)
    result=[]
    for row in rows:
        item=dict(row); k=(row.get('rel'),row.get('token'),row.get('revision'))
        if k in decisions:
            desired,stage=decisions[k]
            item.update(action=desired['action'],state={'sending':'sending','queued':'queued','registered':'applying','reconciled':'confirming'}.get(stage,'applying'),_request_overlay=True)
        elif policy and row.get('kind') in ('modified','deleted'):
            action=(policy.get('payload') or {}).get(row['kind'],'ask')
            item.update(action='pending' if action=='ask' else action,state='policy_pending',_request_overlay=True)
        result.append(item)
    return result
