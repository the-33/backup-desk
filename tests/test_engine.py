from __future__ import annotations
import hashlib, os, threading, time
from dataclasses import replace
from pathlib import Path
import pytest
from rodaje_backup import engine as eng, platform_io as io
from rodaje_backup.config import Profile, read_json, safe_relative

@pytest.fixture
def project(tmp_path,monkeypatch):
    src=tmp_path/'SAMPLE_PROJECT'; src.mkdir(); base=tmp_path/'nas'; base.mkdir()
    root=src.anchor if io.WINDOWS else str(tmp_path)
    p=Profile('local-test','La Espiral',io.volume_info(root)['id'],src.relative_to(root).as_posix(),src.name,str(base),5,True,root if not io.WINDOWS else '')
    monkeypatch.setattr(eng,'BLOCK',1024); monkeypatch.setattr(eng,'FLUSH',2048)
    return src,base,p

def put(src,rel,data):
    p=src/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);return p

def new(p,emit=lambda d:None):return eng.Engine(p,emit)
def ready(e):
    e.cycle()
    e.seen={k:(s,time.monotonic()-100) for k,(s,t) in e.seen.items()}
    e.cycle()

def test_generic_backup_and_hash(project):
    src,base,p=project; put(src,'VIDEO/ROLL_1/A.mov',b'abcd'*2000);put(src,'SONIDO/ROLL_2/b.wav',b'hello');put(src,'arbitrary/folder/empty',b'');(src/'emptydir').mkdir()
    e=new(p); ready(e)
    assert p.destination.name=='SAMPLE_PROJECT_BACKUP'
    assert e.last_snapshot['complete']==3
    for rel in ['VIDEO/ROLL_1/A.mov','SONIDO/ROLL_2/b.wav','arbitrary/folder/empty']:
        assert (p.destination/rel).read_bytes()==(src/rel).read_bytes()
        assert e.store.get(rel)['sha256']==hashlib.sha256((src/rel).read_bytes()).hexdigest()
    assert (p.destination/'emptydir').is_dir()

def test_wait_for_stability(project):
    src,_,p=project;f=put(src,'clip.mov',b'a');e=new(p);e.cycle()
    assert not (p.destination/'clip.mov').exists(); e.seen={k:(s,time.monotonic()-100) for k,(s,t) in e.seen.items()};f.write_bytes(b'abc');e.cycle();assert not (p.destination/'clip.mov').exists()
    ready(e);assert (p.destination/'clip.mov').read_bytes()==b'abc'

def test_writer_open(project):
    src,_,p=project;f=put(src,'video.mov',b'abc');e=new(p)
    if io.WINDOWS:
        ctx=io.win_open(f,0xC0000000,3,3,0x80,'r+b')
    else:
        import contextlib,fcntl
        @contextlib.contextmanager
        def writer():
            with f.open('r+b') as w:fcntl.flock(w,fcntl.LOCK_EX);yield w
        ctx=writer()
    with ctx:
        ready(e);assert not (p.destination/'video.mov').exists();assert e.entries[0].state=='En uso / esperando'
    ready(e);assert (p.destination/'video.mov').read_bytes()==b'abc'

def test_resume_across_clients(project):
    src,_,p=project;data=os.urandom(16384);put(src,'big.mov',data);e=new(p);e.cycle();e.seen={k:(s,time.monotonic()-100) for k,(s,t) in e.seen.items()}
    orig=e.progress
    def pause(entry,phase,n,start,initial=0):
        orig(entry,phase,n,start,initial)
        if phase=='Copiando' and n>=4096:e.stop.set()
    e.progress=pause;e.cycle();part=e.store.parts/(eng.key('big.mov')+'.part');assert 0<part.stat().st_size<len(data);assert not (p.destination/'big.mov').exists()
    copied=part.stat().st_size; phases=[];e2=new(replace(p,id='other-client'));old=e2.progress
    def trace(ent,phase,n,start,initial=0):phases.append((phase,n,initial));old(ent,phase,n,start,initial)
    e2.progress=trace;ready(e2);assert (p.destination/'big.mov').read_bytes()==data;assert any(ph=='Copiando' and init==copied for ph,n,init in phases);assert not part.exists()

def test_corrupt_partial_repaired(project):
    src,_,p=project;data=os.urandom(8192);put(src,'big.mov',data);e=new(p);e.cycle();part=e.store.parts/(eng.key('big.mov')+'.part');part.write_bytes(data[:2048]+b'bad!'+data[2052:4096]);ready(e);assert (p.destination/'big.mov').read_bytes()==data

def test_existing_identical_adopted(project):
    src,_,p=project;put(src,'x.wav',b'abc');put(p.destination,'x.wav',b'abc');e=new(p);ready(e);assert e.store.get('x.wav')['sha256']==hashlib.sha256(b'abc').hexdigest();assert e.entries[0].state=='Verificado'

def test_conflict_preserves_both(project):
    src,_,p=project;put(src,'x.mov',b'old');e=new(p);ready(e);put(src,'x.mov',b'new data');ready(e);r=e.store.get('x.mov');assert r['conflict'];assert (p.destination/'x.mov').read_bytes()==b'old';assert (p.destination/r['target']).read_bytes()==b'new data';assert e.entries[0].state=='Conflicto respaldado';ready(new(p))

def test_deleted_original_never_deletes_backup(project):
    src,_,p=project;f=put(src,'clip',b'hello');e=new(p);ready(e);f.unlink();e.cycle();assert (p.destination/'clip').read_bytes()==b'hello'

def test_existing_destination_never_replaced(project):
    src,_,p=project;put(src,'x',b'new');put(p.destination,'x',b'old');ready(new(p));assert (p.destination/'x').read_bytes()==b'old'

def test_project_exclusive_lock(project):
    src,_,p=project;put(src,'clip',b'hello');e=new(p);e.cycle();seen=[];other=new(p,seen.append)
    with io.project_lock(e.store.meta/'lock'):
        other.cycle();assert seen[-1]['phase']=='Otro ordenador activo';assert not (p.destination/'clip').exists()
    ready(other);assert (p.destination/'clip').exists()

def test_wrong_source_marker(project):
    src,_,p=project;put(src,'clip',b'a');e=new(p);e.cycle();marker=e.store.meta/'project.json';d=read_json(marker);d['volume_id']='different';eng.atomic_json(marker,d);states=[];other=new(p,states.append);other.cycle();assert 'otro disco' in states[-1]['message'];assert not (p.destination/'clip').exists()

def test_source_disconnect_and_return(project,monkeypatch):
    src,_,p=project;put(src,'clip',b'a');events=[];e=new(p,events.append);ready(e);actual=p.resolve;monkeypatch.setattr(Profile,'resolve',lambda self:None);e.cycle();assert events[-1]['phase']=='Esperando disco';assert events[-1]['complete']==1;monkeypatch.setattr(Profile,'resolve',lambda self:actual());e.cycle();assert e.entries[0].state=='Verificado'

def test_destination_unavailable(project):
    src,base,p=project;base.rmdir();put(src,'clip',b'a');events=[];new(p,events.append).cycle();assert events[-1]['phase']=='Esperando NAS';assert not base.exists()

def test_pause_and_resume(project):
    src,_,p=project;put(src,'clip',b'a');events=[];e=new(p,events.append);e.paused.set();e.cycle();assert events[-1]['phase']=='Pausado';assert not p.destination.exists();e.paused.clear();ready(e);assert (p.destination/'clip').exists()

def test_source_symlink_ignored(project):
    src,_,p=project;target=src.parent/'external';target.write_bytes(b'not source')
    try:(src/'symlink').symlink_to(target)
    except OSError:pytest.skip('Symlinks not available')
    e=new(p);ready(e);assert not (p.destination/'symlink').exists();assert e.scan_errors

def test_audit_same_size_mtime_corruption(project):
    src,_,p=project;put(src,'clip',b'good');e=new(p);ready(e);f=p.destination/'clip';s=f.stat();f.write_bytes(b'evil');os.utime(f,ns=(s.st_atime_ns,s.st_mtime_ns));e.audit.set();ready(e);r=e.store.get('clip');assert r['conflict'];assert (p.destination/r['target']).read_bytes()==b'good';assert f.read_bytes()==b'evil'

def test_no_replace_primitive(tmp_path):
    a=tmp_path/'a';b=tmp_path/'b';a.write_bytes(b'a');b.write_bytes(b'b');
    with pytest.raises(OSError):io.publish_no_replace(a,b)
    assert a.read_bytes()==b'a' and b.read_bytes()==b'b'

@pytest.mark.parametrize('bad',['../x','/absolute','a/../../b','C:/x','a\\b'])
def test_reject_unsafe_paths(bad):
    with pytest.raises(ValueError):safe_relative(bad)


def test_monitor_sees_active_other_computer_without_disk(project,monkeypatch):
    src,_,p=project;put(src,'clip.mov',b'abc');writer=new(p);ready(writer)
    snapshot=read_json(writer.store.snapshot)
    snapshot.update(phase='Copiando',host='PC-RODAJE',time=time.time(),current={'file':'next.mov','bytes':100,'total':200,'speed':20})
    eng.atomic_json(writer.store.snapshot,snapshot)
    monkeypatch.setattr(Profile,'resolve',lambda self:None)
    events=[];new(p,events.append).cycle();d=events[-1]
    assert d['remote_active'] and not d['stale'] and d['host']=='PC-RODAJE'
    assert d['complete']==1 and d['current']['bytes']==100 and len(d['backups'])==1
    snapshot['time']=time.time()-eng.STATUS_TTL-10;eng.atomic_json(writer.store.snapshot,snapshot)
    new(p,events.append).cycle();assert not events[-1]['remote_active'] and events[-1]['stale']


def test_catalog_retains_removed_original(project):
    src,_,p=project;f=put(src,'old.mov',b'abc');e=new(p);ready(e);f.unlink();e.cycle()
    snap=read_json(e.store.snapshot)
    assert snap['files']==0 and len(snap['backups'])==1 and snap['backups'][0]['rel']=='old.mov'


def test_attach_existing_backup_without_disk(project,monkeypatch):
    src,_,p=project;put(src,'a',b'abc');e=new(p);ready(e)
    # The fixture uses a local test directory, not an actual SMB share.
    monkeypatch.setattr(io,'WINDOWS',False)
    other=Profile.from_backup(str(p.destination));assert other.identity==p.identity and other.destination==p.destination


def test_interruption_publishes_not_active(project):
    src,_,p=project;put(src,'clip',os.urandom(8192));e=new(p);e.cycle()
    e.seen={k:(s,time.monotonic()-100) for k,(s,t) in e.seen.items()};orig=e.progress
    def stop(entry,phase,n,start,initial=0):
        orig(entry,phase,n,start,initial)
        if phase=='Copiando':e.stop.set()
    e.progress=stop;e.cycle();s=read_json(e.store.snapshot);assert s['phase']=='Interrumpido' and not s['current']
