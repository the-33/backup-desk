"""Tray semantics without Qt or access to the NAS."""
import pytest
from backup_desk.presentation import nas_status, profile_status, tray_summary


@pytest.mark.parametrize('snapshot,expected',[
    ({'phase':'Conectando con NAS','nas_online':None},('waiting','Comprobando…')),
    ({'phase':'Copiando','nas_online':True},('ready','Disponible')),
    ({'phase':'Esperando NAS','nas_online':False},('error','Sin acceso')),
    ({'local_phase':'Conflicto de credenciales SMB','nas_online':None},('error','Credenciales')),
    ({},('unknown','Sin comprobar')),
])
def test_nas_pilot(snapshot,expected):
    assert nas_status(snapshot)==expected


@pytest.fixture
def copying():
    return {'phase':'Copiando','nas_online':True,'bytes':100_000_000,'verified':40_000_000,'files':10,'complete':4,
            'current':{'phase':'Copiando','file':'VIDEO/clip.mov','bytes':10_000_000,'total':20_000_000,'speed':5_000_000}}


def test_tray_copy_summary(copying):
    assert profile_status(copying)=='active'
    data=tray_summary(copying)
    assert data['frac']==.4 and '4/10' in data['progress']
    assert data['speed']=='Escritura: 5,0 MB/s' and data['eta']=='Restante de escritura: 10 s'


def test_tray_verification_not_copying(copying):
    copying['phase']='Verificando temporal NAS';copying['current']['phase']='Verificando temporal NAS'
    data=tray_summary(copying)
    assert profile_status(copying)=='active'
    assert data['speed']=='Fase actual: 5,0 MB/s' and data['eta']=='Restante de fase: 2 s'


def test_tray_historical_progress_not_live(copying):
    copying.update(phase='Esperando disco',stale=True,remote_active=False)
    data=tray_summary(copying)
    assert profile_status(copying)=='waiting'
    assert data['frac']==.4 and 'último registro' in data['progress']
    assert data['speed']=='Velocidad: —' and data['eta']=='Restante: —'


def test_remote_writer_while_local_paused(copying):
    copying.update(phase='Actividad remota: Copiando',local_phase='Pausado',remote_active=True,stale=False)
    assert profile_status(copying,paused=True)=='active'
    assert tray_summary(copying)['speed'].startswith('Escritura:')


def test_no_inventory_is_not_full_backup():
    assert not tray_summary({})['known']
    assert tray_summary({'phase':'Conectando','files':0,'bytes':0,'scan_time':0})['frac']==0
    assert tray_summary({'phase':'Al día','files':0,'bytes':0,'scan_time':1})['frac']==1
    assert profile_status({'phase':'Al día','nas_online':True})=='ready'


def test_paused_and_error_priority(copying):
    assert profile_status({'phase':'Pausado','nas_online':True,'stale':True},True)=='paused'
    assert profile_status({**copying,'nas_online':False})=='error'
    assert profile_status({**copying,'conflicts':1})=='error'
    assert profile_status({'phase':'Esperando / error','nas_online':True})=='error'


@pytest.mark.parametrize('px',[16,20,24,32,40,48,64])
def test_tray_badge_native_pixel_mask(px):
    from collections import Counter
    from backup_desk.presentation import tray_badge_pixels
    pixels=list(tray_badge_pixels(px))
    assert len({(x,y) for x,y,_ in pixels})==len(pixels)
    assert all(0<=x<px and 0<=y<px for x,y,_ in pixels)
    quadrant=Counter(role for x,y,role in pixels if x>=px//2 and y>=px//2)
    assert quadrant['core']>=12
    assert quadrant['light']>=1
    assert quadrant['dark']>=1
    assert not any(x==0 and y==0 for x,y,_ in pixels)


def test_stalled_local_transfer_displays_historical_data(copying):
    from backup_desk.presentation import display_snapshot
    d={**copying,'_received_at':100}
    assert display_snapshot(d,144) is d
    result=display_snapshot(d,146)
    assert result['phase']=='Esperando E/S: Copiando' and result['stale']
    assert nas_status(result)==('waiting','Comprobando…')
    assert tray_summary(result)['speed']=='Velocidad: —'
    assert d['current']['speed']==5_000_000 and not d.get('stale')
