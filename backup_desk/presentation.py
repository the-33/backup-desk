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

def nas_status(d):
    phase=d.get('phase','');local=d.get('local_phase',phase);online=d.get('nas_online')
    if local.startswith('Conflicto de credenciales'):return 'error','Credenciales'
    if online is True:return 'ready','Disponible'
    if online is False:return 'error','Sin acceso'
    if phase.startswith(('Conectando','Esperando NAS')):return 'waiting','Comprobando…'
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
    if d.get('stale') and known:progress+=' (último registro)'
    stage=current.get('phase','');speed=current.get('speed',0) if live else 0
    writing=stage in ('Copiando','Reparando bloques') and live
    speed_text=(('Escritura' if writing else 'Fase actual')+': '+size(speed)+'/s') if speed>0 else 'Velocidad: —'
    if speed>0 and live:
        left=max(0,total-verified-current.get('bytes',0)) if stage=='Copiando' else max(0,current.get('total',0)-current.get('bytes',0))
        eta=('Restante de escritura' if stage=='Copiando' else 'Restante de fase')+': '+duration(left/speed)
    else:eta='Restante: —'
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
