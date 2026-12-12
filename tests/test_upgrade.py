from dataclasses import replace
from pathlib import Path
import hashlib, time, zipfile
import pytest
from backup_desk import platform_io as io, updater
from backup_desk.config import Profile, atomic_json
from backup_desk.engine import Engine, Entry, META

@pytest.fixture
def fake_disks(tmp_path,monkeypatch):
    a=tmp_path/'A'; b=tmp_path/'B'; a.mkdir(); b.mkdir()
    for r in (a,b): (r/'SAMPLE_PROJECT').mkdir()
    disks=[{'root':str(a),'id':'1234:NTFS','hardware_id':'a'*64},{'root':str(b),'id':'5678:NTFS','hardware_id':'b'*64}]
    p=Profile('id','sample','1234:NTFS','SAMPLE_PROJECT','SAMPLE_PROJECT',str(tmp_path/'nas'),hardware_id='a'*64)
    monkeypatch.setattr(io,'WINDOWS',True); monkeypatch.setattr(io,'drives',lambda:disks)
    return a,b,disks,p

def test_drive_letter_changed(fake_disks):
    a,b,disks,p=fake_disks
    assert p.resolve()==a/'SAMPLE_PROJECT'
    disks[0]['root']=str(b); disks[1]['root']=str(a)
    assert p.resolve()==b/'SAMPLE_PROJECT'

def test_wrong_disk_same_folder(fake_disks):
    a,b,disks,p=fake_disks
    disks.pop(0)
    assert p.resolve() is None

def test_hardware_distinguishes_volume_collision(fake_disks):
    a,b,disks,p=fake_disks
    disks[1]['id']=disks[0]['id']
    assert p.resolve()==a/'SAMPLE_PROJECT'
    with pytest.raises(ValueError): replace(p,hardware_id='').resolve()

def test_physical_id_unavailable_fails_closed(fake_disks):
    a,b,disks,p=fake_disks
    disks[0]['hardware_id']=''
    assert p.resolve() is None
    assert replace(p,hardware_id='').resolve()==a/'SAMPLE_PROJECT'

def test_shared_hardware_binding_applies_to_legacy_profile(fake_disks):
    a,b,disks,p=fake_disks
    disks[1]['id']=disks[0]['id']
    assert replace(p,hardware_id='').resolve('a'*64)==a/'SAMPLE_PROJECT'
    with pytest.raises(ValueError): p.resolve('b'*64)

def test_original_profile_schema_compatible(tmp_path):
    p=Profile('id','test','volume','src','src',str(tmp_path))
    assert p.identity==replace(p,hardware_id='a'*64).identity
    assert p.hardware_id==''

def test_discovery_adds_pending_without_marking_verified(tmp_path):
    p=Profile('id','test','volume','src','src',str(tmp_path))
    e=Engine(p,lambda _:None);e.source=tmp_path/'src';e.last_scan=10
    e.entries=[Entry('a',100,1,'Verificado'),Entry('b',200,1,'Verificado')]
    e.discovery=(str(e.source),11,{'a':Entry('a',100,1),'b':Entry('b',300,2),'c':Entry('c',400,1)})
    d=e.snapshot(); assert d['bytes']==800 and d['verified']==100 and d['files']==3
    assert [r['state'] for r in d['rows']]==['Verificado','Esperando estabilidad','Esperando estabilidad']

def release(tag='v1.3.0',**kwargs):
    return {'tag_name':tag,'draft':False,'prerelease':False,'assets':[{'name':updater.ASSET,'state':'uploaded','browser_download_url':f'https://github.com/user/repo/releases/download/{tag}/{updater.ASSET}','digest':'sha256:'+'a'*64,'size':10}],**kwargs}

def test_release_selection():
    assert updater.select_release(release(),'user/repo',current='1.2.0')['tag']=='v1.3.0'
    assert updater.select_release(release('v1.2.0'),'user/repo',current='1.2.0') is None
    assert updater.select_release(release('v1.0.0'),'user/repo') is None
    assert updater.select_release(release('v1.1.0'),'user/repo') is None
    assert updater.select_release(release(prerelease=True),'user/repo') is None
    assert updater.select_release(release(draft=True),'user/repo') is None

@pytest.mark.parametrize('field,value',[('digest',''),('browser_download_url','https://example.com/payload.zip'),('size',0),('size',updater.MAX_SIZE+1)])
def test_invalid_release_asset(field,value):
    r=release();r['assets'][0][field]=value
    with pytest.raises(ValueError):updater.select_release(r,'user/repo',current='1.2.0')

def test_update_archive(tmp_path):
    z=tmp_path/'good.zip';stage=tmp_path/'stage'
    with zipfile.ZipFile(z,'w') as f:
        f.writestr('BackupDesk.exe',b'fake');f.writestr('_internal/lib.dll',b'fake');f.writestr('VERSION','1.2.0')
    updater.extract_package(z,stage,'v1.2.0')
    assert (stage/'_internal/lib.dll').exists()
    with pytest.raises(ValueError):updater.extract_package(z,tmp_path/'wrong','v1.3.0')

@pytest.mark.parametrize('name',['../evil','/absolute','C:/bad','foo\\bar','file:stream','foo.','foo '])
def test_archive_path_traversal(tmp_path,name):
    z=tmp_path/'bad.zip'
    with zipfile.ZipFile(z,'w') as f:f.writestr(name,b'x')
    with pytest.raises(ValueError):updater.extract_package(z,tmp_path/'stage','v1.2.0')

def test_download_rejects_bad_hash(tmp_path,monkeypatch):
    import io as stdio
    monkeypatch.setattr(updater,'DATA',tmp_path);monkeypatch.setattr(updater,'request',lambda _:stdio.BytesIO(b'abc'))
    with pytest.raises(ValueError):updater.download({'url':'https://example.com','size':3,'sha':'0'*64,'tag':'v1.2.0'})
    assert not list(tmp_path.iterdir())

def test_version_parser():
    assert updater.version('v1.10.0')>updater.version('1.9.9')
    for s in ('v1.2.0-beta','1.2','../1.2.3'):
        with pytest.raises(ValueError):updater.version(s)


def test_installation_identity_persists(tmp_path,monkeypatch):
    from backup_desk import config
    monkeypatch.setattr(config,'DATA',tmp_path/'local')
    a=config.local_client_id(); assert len(a)==32 and config.local_client_id()==a
    monkeypatch.setattr(config,'DATA',tmp_path/'second')
    assert config.local_client_id()!=a


def test_latest_private_repo_clear_message(monkeypatch):
    from urllib.error import HTTPError
    def fail(url): raise HTTPError(url,404,'Not Found',{},None)
    monkeypatch.setattr(updater,'request',fail)
    with pytest.raises(ValueError,match='Repositorio privado.*404'):
        updater.latest('owner/repo')


def test_update_milestone_percentages():
    p=updater.progress_percent
    assert [p('Descargando actualización',n,100) for n in (0,50,100)]==[0,40,80]
    assert p('Verificando y preparando archivos',0,0)==85
    assert p('Comprobando requisitos de Windows',0,0)==90
    assert p('Actualización v1.4.5 · esperando',0,0)==92
    assert updater.POLL_MS==180_000


def test_official_package_never_switches_feed(tmp_path,monkeypatch):
    monkeypatch.setattr(updater,'DATA',tmp_path)
    monkeypatch.setattr(updater,'SETTINGS',tmp_path/'updates.json')
    monkeypatch.setattr(updater,'defaults',lambda:{'repo':updater.OFFICIAL_REPO,'enabled':True})
    atomic_json(updater.SETTINGS,{'repo':'other/repo','enabled':False})
    assert updater.settings()=={'repo':updater.OFFICIAL_REPO,'enabled':False}
    updater.configure('other/repo',True)
    assert updater.settings()=={'repo':updater.OFFICIAL_REPO,'enabled':True}


def test_update_throttles_at_github_rate_limit(monkeypatch):
    from urllib.error import HTTPError
    def fail(url): raise HTTPError(url,429,'Rate limited',{'Retry-After':'600'},None)
    monkeypatch.setattr(updater,'request',fail)
    with pytest.raises(updater.UpdateThrottled) as ex:updater.latest('owner/repo')
    assert ex.value.seconds==600


def test_helper_keeps_tray_and_window_restore_independent():
    script=updater.APPLY
    assert 'Windows.Forms.NotifyIcon' in script and 'add_MouseClick' in script
    assert 'if ($form -and ($ShowProgress -or $ShowWindow)) { $form.Show() }' in script
    assert script.index('$parentClosed=$true') < script.index('if ($form -and ($ShowProgress -or $ShowWindow))')
    assert "if (-not $ShowWindow) { $launchArgs+='--tray' }" in script
    assert script.index('handoff.ready') < script.index('Move-Item -LiteralPath $dest -Destination $previous')
    assert "Start-App -Updated" in script
