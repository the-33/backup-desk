"""Shared, immutable UI requests. Only the engine holding a lease consumes them.

Submitting a request never grants permission to mutate backed-up files. The
writer still validates the current policy, source and manifest on reconciliation.
"""
from dataclasses import asdict
import json, time, uuid
from . import platform_io as io
from .config import atomic_json, read_json
from .policy import Policy, load_policy, policy_revision, save_policy
from .actions import allowed, submit_decision
from .moves import relative_path, sync_dir
from .reconciliation import valid_hash

MAX_DECISIONS=100000
MAX_REQUEST_BYTES=64*1024*1024


def current_policy(profile):
    from .engine import Store
    profile.check_destination(); store=Store(profile.destination); store.refresh_meta()
    if not store.dest.parent.is_dir(): raise OSError('El almacenamiento no está disponible')
    marker_path=store.meta/'project.json'; io.check_components(marker_path)
    marker=read_json(marker_path)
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


def enqueue(profile, kind, payload, expected_revision):
    from .engine import Store, ensure_dir
    profile.check_destination(); store=Store(profile.destination); store.refresh_meta()
    marker_path=store.meta/'project.json'; io.check_components(marker_path)
    marker=read_json(marker_path)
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


def pending(store):
    directory=store.meta/'requests'/'inbox'; io.check_components(directory)
    try: paths=[p for p in directory.iterdir() if p.suffix=='.json']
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
            check(); path.unlink(missing_ok=True); results.append(existing); continue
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
        result={'id':path.stem,'ok':ok,'message':message,'time':time.time()}
        check(); atomic_json(receipt,result,before_replace=check); sync_dir(receipt.parent)
        check(); path.unlink(missing_ok=True); sync_dir(path.parent); results.append(result)
    return results


def result_for(profile,ident):
    from .engine import Store
    if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident): raise ValueError('Identificador no válido')
    profile.check_destination(); store=Store(profile.destination); store.refresh_meta()
    marker_path=store.meta/'project.json'; io.check_components(marker_path)
    marker=read_json(marker_path); load_policy(store.meta,marker,profile.identity)
    path=store.meta/'requests'/'results'/(ident+'.json'); io.check_components(path)
    return read_json(path)
