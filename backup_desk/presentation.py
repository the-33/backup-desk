"""Pure presentation helpers; no access to the filesystem or Qt."""
from __future__ import annotations

def size(n):
    n=float(n or 0)
    for unit in ('B','KB','MB','GB','TB','PB'):
        if abs(n)<1000 or unit=='PB': return f'{n:,.1f} {unit}'.replace(',','_').replace('.',',').replace('_','.')
        n/=1000

def duration(s):
    if s is None or s<0 or s>86400*365:return '—'
    s=int(s); h,r=divmod(s,3600); m,ss=divmod(r,60)
    return (f'{h} h ' if h else '')+(f'{m} min ' if m or h else '')+f'{ss} s'

def display_snapshot(snapshot, now):
    """A blocked writer cannot emit UI updates. Use local receipt age, not
    the remote clock, to stop showing an old speed as instantaneous."""
    received=snapshot.get('_received_at')
    if received is None or now-received<=45 or snapshot.get('stale'):
        return snapshot
    from .engine import LIVE_PHASES
    phase=snapshot.get('phase','')
    if phase not in LIVE_PHASES and not snapshot.get('remote_active'):
        return snapshot
    result={**snapshot,'stale':True,'nas_online':None,'remote_active':False,
        'remote_reported':bool(snapshot.get('remote_active')),'inventory_lagging':True,
        'phase':'Esperando E/S: '+phase,
        'message':'Sin actualización del motor durante más de 45 s. Se conserva el último estado; la operación puede seguir pendiente.'}
    return result

def nas_status(d):
    phase=d.get('phase','');local=d.get('local_phase',phase);online=d.get('nas_online')
    if local.startswith('Conflicto de credenciales'):return 'error','Credenciales'
    if online is True:return 'ready','Disponible'
    if online is False:return 'error','Sin acceso'
    if phase.startswith(('Conectando','Esperando NAS','Esperando E/S')):return 'waiting','Comprobando…'
    return 'unknown','Sin comprobar'


def profile_status(d,paused=False):
    phase=d.get('phase','');local=d.get('local_phase',phase);current=d.get('current') or {}
    if local.startswith(('Conflicto de credenciales','Error','Esperando / error')) or d.get('nas_online') is False or d.get('conflicts',0) or d.get('errors') or d.get('states',{}).get('Error',0):return 'error'
    # A locally paused observer can still report a verified remote writer.
    if not d.get('stale') and (d.get('remote_active') or current or phase.startswith(('Copiando','Verificando','Comprobando','Leyendo','Publicando','Guardando','Reparando','Registrando','Abriendo'))):return 'active'
    if paused or phase=='Pausado':return 'paused'
    if phase=='Al día' and not d.get('stale'):return 'ready'
    return 'waiting' if phase or d else 'unknown'


def tray_summary(d):
    current=d.get('current') or {};live=bool(current and not d.get('stale'))
    total=d.get('bytes',0);verified=d.get('verified',0);files=d.get('files',0);complete=d.get('complete',0)
    known=bool(d) and (total>0 or files>0 or bool(d.get('scan_time')))
    frac=min(1,max(0,verified/total if total else (1 if files==complete and known else 0)))
    progress=f'{frac*100:.1f} % · {complete}/{files} archivos' if known else 'Sin inventario'
    if (d.get('stale') or d.get('inventory_lagging')) and known:progress+=' (último registro)'
    stage=current.get('phase','');speed=current.get('speed',0) if live else 0
    writing=stage in ('Copiando','Reparando bloques') and live
    speed_text=(('Escritura' if writing else 'Fase actual')+': '+size(speed)+'/s') if speed>0 else 'Velocidad: —'
    if speed>0 and live:
        left=max(0,total-verified-current.get('bytes',0)) if stage=='Copiando' else max(0,current.get('total',0)-current.get('bytes',0))
        eta=('Restante de escritura' if stage=='Copiando' else 'Restante de fase')+': '+duration(left/speed)
    else:eta='Restante: —'
    if d.get('rates'):
        speed_text='Copia: '+rate_text(d,'write')+' · Verificación: '+rate_text(d,'read')
        total=total_eta_text(d)
        if total!='—': eta='Restante total: '+total
    phase=d.get('phase') or 'Conectando'
    return {'state':phase,'progress':progress,'frac':frac,'known':known,'speed':speed_text,'eta':eta}




def tray_badge_pixels(px):
    """Native-pixel mask: opaque outer edge, light ring and status core.

    Sampling pixel centres avoids blending away a one-pixel ring at 16 px.
    Only pixels inside the badge are returned; the base icon stays intact.
    """
    diameter=min(px,max(11,round(px*.65)))
    radius=diameter/2
    center=px-radius
    ring=max(1,round(px/24))
    inner=max(0,radius-ring)
    core=max(0,inner-ring)
    for y in range(px-diameter,px):
        for x in range(px-diameter,px):
            d2=(x+.5-center)**2+(y+.5-center)**2
            if d2>=radius**2:
                continue
            role='core' if d2<core**2 else 'light' if d2<inner**2 else 'dark'
            yield x,y,role


def rate_text(d, kind):
    from .metrics import clean_metrics, WRITE_PHASES, READ_PHASES
    rates=clean_metrics(d.get('rates'))
    current=d.get('current') or {}
    active=not d.get('stale') and current.get('phase') in (WRITE_PHASES if kind=='write' else READ_PHASES)
    if active and current.get('speed',0)>0:
        return size(current['speed'])+'/s'
    if kind in rates:
        return size(rates[kind]['last'])+'/s · última'
    return '—'


def total_eta_text(d):
    from .metrics import estimate_info
    import math
    def suffix(missing):
        return ' · parcial (sin '+('verificación' if missing==['read'] else 'copia' if missing==['write'] else 'mediciones')+')' if missing else ''
    live=not d.get('stale') and not d.get('remote_progress_delayed') and not d.get('inventory_reconciling') and not d.get('inventory_lagging') and (d.get('phase') not in ('Pausado','Esperando disco','Esperando NAS','Esperando / error','Error','Deteniendo'))
    if live:
        current, missing=estimate_info(d)
        if current is not None: return duration(current)+suffix(missing)
    old=d.get('estimated_seconds')
    if isinstance(old,(int,float)) and math.isfinite(old) and old>=0:
        return duration(old)+' · última'+suffix(d.get('estimated_missing',[]))
    return '—'


def folder_rows(d):
    """Presentation-only hierarchy, including historical NAS-only records.

    Parent aggregates are not added into the global total. Old flat snapshots
    are supported until the next complete scan publishes the new hierarchy.
    """
    from .metrics import inventory_only
    groups={}
    def ensure(path):
        return groups.setdefault(path,{'path':path,'bytes':0,'verified':0,'files':0,'done':0,'nas_only':0})
    def parents(path):
        parts=path.split('/')
        return ['/'.join(parts[:i]) for i in range(1,len(parts)+1)]
    if d.get('group_schema')==2:
        for g in d.get('groups',[]):
            if g.get('path'): groups[g['path']]={**g,'nas_only':0}
    elif isinstance(d.get('rows'),list) and not d.get('rows_truncated'):
        # Old group rows were exclusive, not recursive. Rebuild exact paths
        # from the complete file list instead of summing overlapping buckets.
        for g in d.get('groups',[]):
            if g.get('path'):
                for path in parents(g['path']):ensure(path)
        for row in d['rows']:
            parts=row['rel'].split('/')[:-1]
            for path in parents('/'.join(parts)) if parts else ['(raíz)']:
                g=ensure(path); ok=row['state'] in ('Verificado','Conflicto respaldado')
                g['bytes']+=row['size'];g['verified']+=row['size'] if ok else 0;g['files']+=1;g['done']+=int(ok)
    else:
        for g in d.get('groups',[]):
            if not g.get('path'):continue
            for path in parents(g['path']):
                dest=ensure(path)
                for k in ('bytes','verified','files','done'):dest[k]+=g[k]
    for record in inventory_only(d):
        parts=record['rel'].split('/')[:-1]
        for path in (['(raíz)'] if not parts else ['/'.join(parts[:i]) for i in range(1,len(parts)+1)]):
            g=groups.setdefault(path,{'path':path,'bytes':0,'verified':0,'files':0,'done':0,'nas_only':0})
            g['nas_only']+=1
    # Old versions only supplied leaf groups of at most two levels. Synthesize
    # missing parents from their immediate children, not from already counted parents.
    for path in sorted(list(groups),key=lambda p:p.count('/'),reverse=True):
        if '/' not in path: continue
        parent=path.rsplit('/',1)[0]
        if parent not in groups:
            children=[g for k,g in groups.items() if '/' in k and k.rsplit('/',1)[0]==parent]
            groups[parent]={'path':parent,**{k:sum(g[k] for g in children) for k in ('bytes','verified','files','done','nas_only')}}
    return sorted(groups.values(),key=lambda g:(g['path'].count('/'),g['path'].casefold()))
