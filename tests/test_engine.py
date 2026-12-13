from __future__ import annotations
import hashlib, os, threading, time
from dataclasses import replace
from pathlib import Path
import pytest
from backup_desk import engine as eng, platform_io as io
from backup_desk.config import Profile, read_json, safe_relative

@pytest.fixture
def project(tmp_path,monkeypatch):
    src=tmp_path/'SAMPLE_PROJECT'; src.mkdir(); base=tmp_path/'nas'; base.mkdir()
    root=src.anchor if io.WINDOWS else str(tmp_path)
    p=Profile('local-test','Sample Project',io.volume_info(root)['id'],src.relative_to(root).as_posix(),src.name,str(base),5,True,root if not io.WINDOWS else '')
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
        other.cycle();assert seen[-1]['phase']=='Esperando bloqueo de la NAS';assert not seen[-1]['remote_active'];assert not (p.destination/'clip').exists()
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
    snapshot.update(phase='Copiando',host='PC-SAMPLE',time=time.time(),current={'file':'next.mov','bytes':100,'total':200,'speed':20})
    eng.atomic_json(writer.store.snapshot,snapshot)
    monkeypatch.setattr(Profile,'resolve',lambda self:None)
    events=[]
    with io.project_lock(writer.store.meta/'lock'):
        new(p,events.append).cycle()
    d=events[-1]
    assert d['remote_active'] and not d['stale'] and d['host']=='PC-SAMPLE'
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


def test_verification_precedes_publication(project):
    src,_,p=project; data=os.urandom(8192); put(src,'video.mov',data)
    observed=[]; e=new(p,observed.append); final=p.destination/'video.mov'
    part=e.store.parts/(eng.key('video.mov')+'.part'); original=e.progress
    def trace(entry,phase,n,start,initial=0):
        if phase=='Verificando temporal NAS':
            assert part.stat().st_size==len(data)
            assert not final.exists() and e.store.get(entry.rel) is None
        original(entry,phase,n,start,initial)
    e.progress=trace; ready(e)
    phases=[d['phase'] for d in observed]
    assert phases.index('Copiando')<phases.index('Verificando temporal NAS')<phases.index('Publicando copia')<phases.index('Registrando verificación')
    assert final.read_bytes()==data and not part.exists()
    assert e.store.get('video.mov')['sha256']==hashlib.sha256(data).hexdigest()


def test_resume_complete_partial_after_interrupted_verification(project):
    src,_,p=project; data=os.urandom(8192);put(src,'video.mov',data); e=new(p)
    original=e.progress
    def trace(entry,phase,n,start,initial=0):
        original(entry,phase,n,start,initial)
        if phase=='Verificando temporal NAS' and n>=1024:e.stop.set()
    e.progress=trace;ready(e)
    part=e.store.parts/(eng.key('video.mov')+'.part')
    assert part.read_bytes()==data and not (p.destination/'video.mov').exists()
    events=[];e2=new(p,events.append);ready(e2)
    assert any(d['phase']=='Comprobando checkpoints' for d in events)
    assert any(d['phase']=='Verificando temporal NAS' for d in events)
    assert not any(d['phase']=='Copiando' for d in events)
    assert (p.destination/'video.mov').read_bytes()==data


def test_existing_file_verification_distinct_from_partial(project):
    src,_,p=project; put(src,'clip.mov',b'abc');put(p.destination,'clip.mov',b'abc')
    events=[];ready(new(p,events.append));phases=[d['phase'] for d in events]
    assert 'Verificando copia existente' in phases and 'Leyendo origen' in phases
    assert 'Verificando temporal NAS' not in phases and 'Copiando' not in phases


def test_recent_snapshot_is_advisory_without_lock_probe(project,monkeypatch):
    src,_,p=project;put(src,'clip',b'abc');writer=new(p);ready(writer)
    s=read_json(writer.store.snapshot);s.update(host='PC-SAMPLE',phase='Verificando temporal NAS',time=time.time())
    eng.atomic_json(writer.store.snapshot,s);monkeypatch.setattr(Profile,'resolve',lambda self:None)
    events=[];new(p,events.append).cycle()
    assert events[-1]['remote_active'] and not events[-1]['stale']
    assert events[-1]['lock_observation'] is None and not events[-1]['lock_busy']


def test_own_previous_session_is_not_remote(project):
    src,_,p=project;put(src,'clip',b'abc');writer=eng.Engine(p,lambda _:None,client_id='same-installation');ready(writer)
    s=read_json(writer.store.snapshot);s.update(host='old-host-name',phase='Copiando',time=time.time());eng.atomic_json(writer.store.snapshot,s)
    events=[];e=eng.Engine(p,events.append,client_id='same-installation')
    with io.project_lock(writer.store.meta/'lock'):e.cycle()
    assert not events[-1]['remote_active'] and events[-1]['lock_busy']
    assert 'este equipo' in events[-1]['message']


def test_separate_clients_with_identical_host_name(project,monkeypatch):
    src,_,p=project;put(src,'clip',b'abc');writer=eng.Engine(p,lambda _:None,client_id='writer-id');ready(writer)
    s=read_json(writer.store.snapshot);s.update(phase='Verificando temporal NAS',time=time.time());eng.atomic_json(writer.store.snapshot,s)
    monkeypatch.setattr(Profile,'resolve',lambda self:None)
    events=[];e=eng.Engine(p,events.append,client_id='reader-id')
    with io.project_lock(writer.store.meta/'lock'):e.cycle()
    assert events[-1]['remote_active']


def test_busy_non_lock_file_is_not_remote_writer(project,monkeypatch):
    src,_,p=project;put(src,'clip',b'abc');events=[];e=new(p,events.append)
    def occupied():raise io.BusyFile('metadato ocupado')
    monkeypatch.setattr(e.store,'prepare',occupied);e.cycle()
    assert events[-1]['phase']=='Esperando / error' and not events[-1]['remote_active']

# Checkpoint tests instrument the actual partial data IO (not network timing).
from contextlib import contextmanager
from backup_desk.checkpoints import HEADER, HASH_SIZE, Journal


def interrupt_copy(p,at):
    e=new(p); original=e.progress
    def stop_after(entry,phase,n,start,initial=0):
        original(entry,phase,n,start,initial)
        if phase=='Copiando' and n>=at:e.stop.set()
    e.progress=stop_after;ready(e)
    return e


def interrupt_verify(p):
    e=new(p); original=e.progress
    def stop_after(entry,phase,n,start,initial=0):
        original(entry,phase,n,start,initial)
        if phase=='Verificando temporal NAS':e.stop.set()
    e.progress=stop_after;ready(e)
    return e


def track_partial_io(monkeypatch):
    counters={'prefix_read':0,'write':0,'verify_read':0}
    orig_writer=io.partial_writer;orig_reader=io.stable_reader
    class Count:
        def __init__(self,f,metric):self.f=f;self.metric=metric
        def __getattr__(self,name):return getattr(self.f,name)
        def read(self,n=-1):
            b=self.f.read(n);counters[self.metric]+=len(b);return b
        def write(self,b):
            n=self.f.write(b);counters['write']+=n;return n
    @contextmanager
    def writer(path):
        with orig_writer(path) as f:yield Count(f,'prefix_read') if path.suffix=='.part' else f
    @contextmanager
    def reader(path):
        with orig_reader(path) as f:yield Count(f,'verify_read') if path.suffix=='.part' else f
    monkeypatch.setattr(io,'partial_writer',writer);monkeypatch.setattr(io,'stable_reader',reader)
    return counters


def test_checkpoint_resume_reduces_remote_reads(project,monkeypatch):
    src,_,p=project;data=os.urandom(10*eng.FLUSH+123);put(src,'clip.mov',data)
    offset=6*eng.FLUSH+eng.BLOCK;e=interrupt_copy(p,offset)
    part=e.store.parts/(eng.key('clip.mov')+'.part');journal=part.with_suffix('.checkpoints')
    assert part.stat().st_size==offset
    assert journal.stat().st_size==HEADER.size+6*HASH_SIZE
    counters=track_partial_io(monkeypatch);events=[];e2=new(replace(p,id='second'),events.append);ready(e2)
    assert counters=={'prefix_read':eng.FLUSH+eng.BLOCK,'write':len(data)-offset,'verify_read':len(data)}
    assert counters['prefix_read']<offset
    assert (p.destination/'clip.mov').read_bytes()==data
    assert e2.store.get('clip.mov')['sha256']==hashlib.sha256(data).hexdigest()
    assert not part.exists() and not journal.exists()
    assert any(d['phase']=='Comprobando checkpoints' for d in events)


def test_checkpointed_corruption_repaired_selectively(project,monkeypatch):
    src,_,p=project;data=os.urandom(6*eng.FLUSH+333);put(src,'clip.mov',data)
    e=interrupt_verify(p);part=e.store.parts/(eng.key('clip.mov')+'.part')
    assert part.read_bytes()==data
    with part.open('r+b') as f:f.seek(100);f.write(bytes([data[100]^0xff]))
    counters=track_partial_io(monkeypatch);events=[];e2=new(p,events.append);ready(e2)
    assert counters=={'prefix_read':0,'write':eng.FLUSH,'verify_read':len(data)*2}
    assert (p.destination/'clip.mov').read_bytes()==data
    assert any(d['phase']=='Reparando bloques' for d in events)
    assert e2.store.get('clip.mov')['sha256']==hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize('damage',['torn_tail','truncated_partial','bad_hash','bad_header','missing_journal'])
def test_invalid_or_legacy_journal_is_recoverable(project,damage):
    src,_,p=project;data=os.urandom(8*eng.FLUSH+33);put(src,'clip.mov',data)
    e=interrupt_copy(p,5*eng.FLUSH+eng.BLOCK);part=e.store.parts/(eng.key('clip.mov')+'.part');journal=part.with_suffix('.checkpoints')
    if damage=='torn_tail':
        with journal.open('ab') as f:f.write(b'incomplete')
    elif damage=='truncated_partial':
        with part.open('r+b') as f:f.truncate(2*eng.FLUSH+15)
    elif damage=='bad_hash':
        with journal.open('r+b') as f:f.seek(HEADER.size);f.write(b'\x00'*HASH_SIZE)
    elif damage=='bad_header':
        with journal.open('r+b') as f:f.write(b'bad data')
    elif damage=='missing_journal':journal.unlink()
    ready(new(p));assert (p.destination/'clip.mov').read_bytes()==data
    assert not part.exists() and not journal.exists()


def test_checkpoint_source_changed_same_size_and_mtime(project):
    src,_,p=project;data=os.urandom(7*eng.FLUSH);f=put(src,'clip.mov',data);st=f.stat()
    e=interrupt_verify(p);newdata=bytes([data[0]^0xff])+data[1:]
    f.write_bytes(newdata);os.utime(f,ns=(st.st_atime_ns,st.st_mtime_ns))
    ready(new(p));assert (p.destination/'clip.mov').read_bytes()==newdata


def test_checkpoint_write_interrupted_after_data_flush(project,monkeypatch):
    src,_,p=project;data=os.urandom(7*eng.FLUSH);put(src,'clip.mov',data)
    original=Journal.commit
    def fault(self,index,sha,part):
        if index==2:
            part.flush();os.fsync(part.fileno());raise eng.Interrupted()
        original(self,index,sha,part)
    monkeypatch.setattr(Journal,'commit',fault);e=new(p);ready(e)
    part=e.store.parts/(eng.key('clip.mov')+'.part')
    assert part.stat().st_size==3*eng.FLUSH and not (p.destination/'clip.mov').exists()
    monkeypatch.setattr(Journal,'commit',original);ready(new(p))
    assert (p.destination/'clip.mov').read_bytes()==data


def test_checkpoint_repair_interrupted_never_publishes(project):
    src,_,p=project;data=os.urandom(6*eng.FLUSH);put(src,'clip.mov',data)
    e=interrupt_verify(p);part=e.store.parts/(eng.key('clip.mov')+'.part')
    with part.open('r+b') as f:f.seek(100);f.write(bytes([data[100]^0xff]));f.seek(eng.BLOCK+5);f.write(bytes([data[eng.BLOCK+5]^0xff]))
    e2=new(p);original=e2.progress
    def stop(entry,phase,n,start,initial=0):
        original(entry,phase,n,start,initial)
        if phase=='Reparando bloques' and n>=eng.BLOCK:e2.stop.set()
    e2.progress=stop;ready(e2);assert part.exists() and not (p.destination/'clip.mov').exists()
    ready(new(p));assert (p.destination/'clip.mov').read_bytes()==data


def test_checkpoint_transfer_block_can_change(project):
    src,_,p=project;data=os.urandom(6*eng.FLUSH+9);put(src,'clip.mov',data)
    interrupt_copy(p,3*eng.FLUSH+eng.BLOCK)
    e=new(p);e.block=257;ready(e)
    assert (p.destination/'clip.mov').read_bytes()==data


def test_checkpoint_final_verification_failure_never_publishes(project,monkeypatch):
    src,_,p=project;data=os.urandom(4*eng.FLUSH);put(src,'clip.mov',data)
    e=new(p);original=e._verify_partial
    def failed(*args):
        sha,bad=original(*args);return '0'*64,[0]
    monkeypatch.setattr(e,'_verify_partial',failed);ready(e)
    assert not (p.destination/'clip.mov').exists() and e.store.get('clip.mov') is None
    ready(new(p));assert (p.destination/'clip.mov').read_bytes()==data


def test_new_profile_setting_keeps_project_identity_and_legacy_default(project):
    _,_,p=project;old=p.to_dict();assert 'transfer_block_mib' not in old
    chosen=replace(p,transfer_block_mib=8)
    assert chosen.identity==p.identity and chosen.to_dict()['transfer_block_mib']==8
    assert new(chosen).block==8*1024*1024


def test_legacy_namespace_reuses_partial_and_checkpoint(project, monkeypatch):
    src, _, p = project
    legacy = p.destination/'.rodaje-backup'
    legacy.mkdir(parents=True)
    data = os.urandom(8*eng.FLUSH+33)
    put(src,'legacy.mov',data)
    offset=5*eng.FLUSH+eng.BLOCK
    old=interrupt_copy(p,offset)
    assert old.store.meta==legacy
    part=old.store.parts/(eng.key('legacy.mov')+'.part')
    journal=part.with_suffix('.checkpoints')
    assert part.stat().st_size==offset and journal.exists()
    counters=track_partial_io(monkeypatch)
    resumed=new(p); ready(resumed)
    assert resumed.store.meta==legacy and not (p.destination/eng.META).exists()
    assert counters['write']==len(data)-offset
    assert (p.destination/'legacy.mov').read_bytes()==data
    assert not part.exists() and not journal.exists()


def test_legacy_conflict_target_and_monitoring(project,monkeypatch):
    src,_,p=project
    legacy=p.destination/'.rodaje-backup';legacy.mkdir(parents=True)
    put(src,'clip',b'old');e=new(p);ready(e)
    put(src,'clip',b'new data');ready(e)
    record=e.store.get('clip')
    assert record['target'].startswith('.rodaje-backup/conflicts/')
    assert e.store.target('clip',record).read_bytes()==b'new data'
    assert (p.destination/'clip').read_bytes()==b'old'
    with monkeypatch.context() as m:
        m.setattr(io,'WINDOWS',False)
        assert Profile.from_backup(str(p.destination)).identity==p.identity
    other=new(p);ready(other)
    assert other.entries[0].state=='Conflicto respaldado'
    with io.project_lock(legacy/'lock'):
        events=[];watcher=new(p,events.append);watcher.cycle()
        assert events[-1]['phase']=='Esperando bloqueo de la NAS'
    assert not (p.destination/eng.META).exists()


def test_ambiguous_metadata_refuses_to_write(project):
    src,_,p=project;put(src,'clip',b'data')
    (p.destination/'.rodaje-backup').mkdir(parents=True)
    (p.destination/eng.META).mkdir()
    events=[];new(p,events.append).cycle()
    assert 'Dos directorios' in events[-1]['message']
    assert not (p.destination/'clip').exists()
    assert not list((p.destination/eng.META).iterdir())
    assert not list((p.destination/'.rodaje-backup').iterdir())


def test_new_projects_use_new_metadata(project):
    src,_,p=project;put(src,'clip',b'data');e=new(p);ready(e)
    assert e.store.meta.name=='.backup-desk'
    assert (e.store.meta/'project.json').exists()
    assert not (p.destination/'.rodaje-backup').exists()


@pytest.mark.parametrize('name',['.rodaje-backup','.backup-desk'])
def test_both_metadata_names_reserved(project,name):
    src,_,p=project;put(src,name+'/ignored',b'data');e=new(p);ready(e)
    assert e.scan_errors and e.entries==[]
    assert not (p.destination/name/'ignored').exists()


def test_slow_small_files_drain_without_full_rescan(project,monkeypatch):
    src,_,p=project
    for i in range(12): put(src,f'folder/{i:02}.txt',str(i).encode())
    e=new(p); e.cycle()
    e.seen={k:(s,time.monotonic()-100) for k,(s,t) in e.seen.items()}
    elapsed=[0.]; clock=time.monotonic
    monkeypatch.setattr(eng.time,'monotonic',lambda:clock()+elapsed[0])
    process=e.process; scans=[]; scan=e.scan
    def counted_scan(): scans.append(1); scan()
    def slow_file(entry):
        process(entry); elapsed[0]+=20 # exceeds the old 15-second queue limit per file
    e.scan=counted_scan; e.process=slow_file; e.cycle()
    assert len(scans)==1 and e.last_snapshot['complete']==12
    assert all((p.destination/f'folder/{i:02}.txt').read_bytes()==str(i).encode() for i in range(12))


def test_reconciliation_reads_each_manifest_once(project,monkeypatch):
    src,_,p=project
    for i in range(25): put(src,f'folder/{i}.txt',b'data')
    e=new(p); ready(e)
    original=eng.read_json; reads=[]
    def tracked(path,*args,**kwargs):
        if path.parent==e.store.records: reads.append(path)
        return original(path,*args,**kwargs)
    monkeypatch.setattr(eng,'read_json',tracked)
    e.cycle()
    assert len(reads)==25 and len(set(reads))==25
    assert e.last_snapshot['complete']==25
    # A missing destination must not be reported as still verified.
    (p.destination/'folder/0.txt').unlink(); e.cycle()
    assert (p.destination/'folder/0.txt').read_bytes()==b'data'


def test_discovery_updates_queue_without_authorizing_writes(project):
    src,_,p=project; put(src,'old.txt',b'old'); e=new(p); ready(e)
    f=put(src,'new.txt',b'new'); old=src/'old.txt'; old.unlink(); st=f.stat()
    e.discovery=(str(e.source),e.last_scan+1,{'new.txt':eng.Entry('new.txt',st.st_size,st.st_mtime_ns)})
    assert e.merge_discovery()
    assert [x.state for x in e.entries]==['Esperando estabilidad']
    assert (p.destination/'old.txt').read_bytes()==b'old'
    assert not (p.destination/'new.txt').exists()
    assert e.store.catalog['old.txt']['sha256']
    e.seen={k:(s,time.monotonic()-100) for k,(s,t) in e.seen.items()}
    e.promote_stable(); assert e.entries[0].state=='Pendiente'


def test_heartbeat_refreshes_slow_remote_scan(project,monkeypatch):
    src,_,p=project; put(src,'clip',b'data'); writer=eng.Engine(p,lambda _:None,client_id='writer'); ready(writer)
    snap=read_json(writer.store.snapshot)
    snap.update(phase='Escaneando',time=time.time()-100)
    eng.atomic_json(writer.store.snapshot,snap)
    eng.atomic_json(writer.store.activity,{**snap,'time':time.time(),'scan_count':47,'message':'Escaneando · 47 archivos examinados'})
    monkeypatch.setattr(Profile,'resolve',lambda self:None)
    events=[]; reader=eng.Engine(p,events.append,client_id='reader')
    with io.project_lock(writer.store.meta/'lock'):
        reader.cycle(); d=events[-1]
        assert d['remote_active'] and d['phase']=='Actividad remota: Escaneando'
        assert d['local_phase']=='Esperando disco' and d['scan_count']==47
        assert '47 archivos' in d['message']
    # The observer cannot know the instant of release without probing.
    eng.atomic_json(writer.store.activity,{**snap,'phase':'Al día','time':time.time()})
    reader.cycle(); assert not events[-1]['remote_active']


def test_local_probe_before_network_failure(project,monkeypatch):
    src,base,p=project; base.rmdir(); e=new(p)
    assert e.probe_local()==src and e.local_probe[1]==src
    e.cycle(); assert e.phase=='Esperando NAS' and not base.exists()


def test_diskless_observer_fresh_heartbeat_from_new_session(project,monkeypatch):
    src,_,p=project; put(src,'clip',b'data'); writer=eng.Engine(p,lambda _:None,client_id='writer'); ready(writer)
    snapshot=read_json(writer.store.snapshot)
    snapshot.update(time=time.time()-120,session='old-session',host='PC-OLD',client_id='old',inventory_time=time.time()-120)
    eng.atomic_json(writer.store.snapshot,snapshot)
    eng.atomic_json(writer.store.activity,{'schema':1,'session':'new-session','client_id':'writer','host':'PC-WRITER','time':time.time(),'phase':'Copiando','message':'Nuevo archivo','current':{'file':'next.mov','bytes':1,'total':10},'inventory_time':time.time()})
    def must_not_resolve(*args):raise AssertionError('NAS observer must not enumerate local devices')
    monkeypatch.setattr(Profile,'resolve',must_not_resolve)
    events=[]; reader=eng.Engine(p,events.append,client_id='reader')
    with io.project_lock(writer.store.meta/'lock'):
        reader.observe_without_disk();d=events[-1]
        assert d['remote_active'] and d['host']=='PC-WRITER' and d['current']['file']=='next.mov'
        assert d['complete']==1 and d['inventory_lagging'] and d['inventory_read_ok']
        assert d['inventory_time']<d['heartbeat_time']
    reader.observe_without_disk();d=events[-1]
    assert d['remote_active'] and d['remote_reported'] and d['lock_observation'] is None


def test_heartbeat_without_inventory_is_observable(project):
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    writer.store.snapshot.unlink()
    eng.atomic_json(writer.store.activity,{'schema':1,'session':'new','client_id':'writer','host':'PC-WRITER','time':time.time(),'phase':'Escaneando','message':'Cargando','current':{}})
    events=[];reader=eng.Engine(p,events.append,client_id='reader')
    with io.project_lock(writer.store.meta/'lock'):
        reader.observe_without_disk();d=events[-1]
        assert d['remote_active'] and not d['inventory_read_ok'] and d['inventory_lagging']


def test_fresh_inventory_progress_not_overridden_by_heartbeat(project):
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    snapshot=read_json(writer.store.snapshot)
    eng.atomic_json(writer.store.activity,{**snapshot,'time':time.time()-10,'phase':'Copiando','complete':0,'verified':0})
    events=[];reader=eng.Engine(p,events.append,client_id='reader');reader.observe_without_disk()
    assert events[-1]['complete']==1 and not events[-1]['remote_active']


def test_full_depth_groups_and_deleted_source_record(project):
    from backup_desk.metrics import inventory_only
    src,_,p=project;f=put(src,'A/B/C/D/clip',b'data');writer=new(p);ready(writer)
    d=writer.last_snapshot;groups={g['path']:g for g in d['groups']}
    assert all(groups[k]['verified']==4 for k in ('A','A/B','A/B/C','A/B/C/D'))
    assert d['verified']==4 and not inventory_only(d)
    f.unlink();writer.cycle();assert (p.destination/'A/B/C/D/clip').read_bytes()==b'data'
    assert [r['rel'] for r in inventory_only(writer.last_snapshot)]==['A/B/C/D/clip']


def test_interrupted_reconciliation_does_not_replace_previous_inventory(project):
    src,_,p=project;put(src,'clip',b'data');writer=new(p);ready(writer)
    previous=read_json(writer.store.snapshot)
    observer=eng.Engine(p,lambda _:None)
    observer._scan_previous=previous;observer.phase='Interrumpido'
    d=observer.snapshot()
    assert d['complete']==previous['complete'] and d['verified']==previous['verified']
    assert d['inventory_reconciling'] and d['inventory_time']==previous['inventory_time']


def test_windows_telemetry_fallback_preserves_share_delete(tmp_path,monkeypatch):
    from contextlib import contextmanager
    path=tmp_path/'status.json';eng.atomic_json(path,{'schema':1,'phase':'Copiando','time':123})
    monkeypatch.setattr(io,'WINDOWS',True)
    def unsupported(*args):raise OSError(22,'SMB server rejects requested open flags')
    @contextmanager
    def share_all(path,access,share,disposition,flags,mode):
        assert share==7 and access==0x80000000 and disposition==3
        with path.open('rb') as f:yield f
    monkeypatch.setattr(io,'read_monitor_bytes',unsupported)
    monkeypatch.setattr(io,'win_open',share_all)
    assert eng.read_telemetry(path)['phase']=='Copiando'
    assert eng.read_telemetry(tmp_path/'missing.json') is None
    path.write_text('{invalid',encoding='utf-8')
    with pytest.raises(ValueError):eng.read_telemetry(path)


def test_remote_upgrade_writer_and_reader_live_metrics(project,monkeypatch):
    # Exercise actual telemetry files and OS lock, including Windows CI.
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    events=[];reader=eng.Engine(p,events.append,client_id='reader')
    previous=read_json(writer.store.snapshot)
    legacy={k:v for k,v in previous.items() if k not in ('rates','estimated_seconds','estimated_missing','inventory_time','group_schema')}
    legacy.update(phase='Copiando',time=time.time(),current={'phase':'Copiando','file':'old.mov','total':1000,'bytes':200,'speed':200})
    with io.project_lock(writer.store.meta/'lock') as lock:
        eng.atomic_json(writer.store.snapshot,legacy)
        reader.observe_without_disk();assert events[-1]['remote_active'] and events[-1]['current']['file']=='old.mov'
        # Upgrade the writer; no change in reader installation/profile.
        writer.session='upgraded-writer';writer.lease=eng.Lease(lock)
        writer.entries=[eng.Entry('done.mov',100,1,'Verificado'),eng.Entry('new.mov',1000,1,'En curso')]
        writer.last_scan=time.time();writer.phase='Copiando';writer.current={'phase':'Copiando','file':'new.mov','total':1000,'bytes':300,'speed':200}
        writer.metrics.rates={'write':{'rate':100,'last':200,'time':time.time()},'read':{'rate':50,'last':75,'time':time.time()}}
        writer.update(force=True,publish=True)
        with writer.heartbeat():
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                a=read_json(writer.store.activity,{})
                if a and a.get('session')==writer.session:break
                time.sleep(.01)
            else:pytest.fail('Heartbeat was not published')
            reader.observe_without_disk();d=events[-1]
            assert d['remote_active'] and not d['inventory_lagging']
            assert d['verified']==100 and d['files']==2 and d['current']['file']=='new.mov'
            assert d['rates']==writer.metrics.rates and d['estimated_seconds']==27
            # A local update that is not written must not advertise newer inventory.
            published=writer._published_inventory_time
            writer.current['bytes']=400;writer.update(force=True,shared=False)
            assert writer._published_inventory_time==published
            assert writer.last_snapshot['estimated_seconds']==26
        writer.lease=None


def test_remote_freshness_uses_observed_advancement_when_clocks_differ(project):
    _,_,p=project;reader=eng.Engine(p,lambda _:None)
    data={'host':'writer','session':'s','time':time.time()-300}
    assert not reader._recent_telemetry('inventory',data)
    assert reader._recent_telemetry('inventory',{**data,'time':data['time']+1})
    assert not reader._recent_telemetry('inventory',data)


def test_newer_terminal_heartbeat_does_not_revive_older_active_inventory(project):
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    snap=read_json(writer.store.snapshot);snap.update(phase='Copiando',time=time.time()-1)
    eng.atomic_json(writer.store.snapshot,snap)
    eng.atomic_json(writer.store.activity,{**snap,'phase':'Al día','time':time.time()})
    events=[];reader=eng.Engine(p,events.append,client_id='reader')
    with io.project_lock(writer.store.meta/'lock'):
        reader.observe_without_disk();assert not events[-1]['remote_active']


def test_remote_publication_failure_announced_without_losing_last_inventory(project,monkeypatch):
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    events=[];reader=eng.Engine(p,events.append,client_id='reader')
    original=eng.atomic_json
    with io.project_lock(writer.store.meta/'lock') as lock:
        writer.lease=eng.Lease(lock);writer.phase='Copiando';writer.current={'phase':'Copiando','file':'new.mov','total':100,'bytes':20,'speed':10}
        published=writer._published_inventory_time
        def fail_inventory(path,data,**kwargs):
            if path==writer.store.snapshot:raise PermissionError('test SMB rename contention')
            return original(path,data,**kwargs)
        monkeypatch.setattr(eng,'atomic_json',fail_inventory)
        writer.update(force=True,publish=True)
        assert writer._published_inventory_time==published
        with writer.heartbeat():
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                a=read_json(writer.store.activity,{})
                if a and a.get('inventory_publish_error'):break
                time.sleep(.01)
            else:pytest.fail('Heartbeat did not report publication failure')
            reader.observe_without_disk();d=events[-1]
            assert d['remote_active'] and d['inventory_lagging'] and d['verified']==4
            assert 'test SMB rename contention' in d['monitor_error']
        writer.lease=None



def test_legacy_smb_lstat_failure_does_not_hide_remote_telemetry(project,monkeypatch):
    from contextlib import contextmanager
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    legacy=writer.store.dest/'.rodaje-backup'
    writer.store.meta.rename(legacy);writer.store.set_meta(legacy)
    now=time.time();snapshot=read_json(writer.store.snapshot)
    snapshot.update(phase='Verificando temporal NAS',time=now,host='PC-WRITER',client_id='writer',current={'phase':'Verificando temporal NAS','file':'clip','bytes':2,'total':4,'speed':1},rates={'read':{'rate':1,'last':1,'time':now}},estimated_seconds=2)
    eng.atomic_json(writer.store.snapshot,snapshot)
    eng.atomic_json(writer.store.activity,{**snapshot,'time':now-1})
    real_is_link=io.is_link;native_errors=[];attribute_checks=[]
    def invalid_handle(path):
        if path.name in ('status.json','activity.json'):
            ex=OSError(22,'Invalid handle');ex.winerror=6;raise ex
        return real_is_link(path)
    def attributes(path):
        attribute_checks.append(path.name);return 0x80
    def unsupported(*args):
        if args[0].name=='project.json': return args[0].read_bytes()
        native_errors.append(args[0].name);raise OSError(22,'Invalid handle')
    monkeypatch.setattr(io,'WINDOWS',True)
    monkeypatch.setattr(io,'is_link',invalid_handle)
    monkeypatch.setattr(io,'telemetry_attributes',attributes)
    monkeypatch.setattr(io,'read_monitor_bytes',unsupported)
    @contextmanager
    def share_all(path,access,share,disposition,flags,mode):
        assert share==7
        with path.open('rb') as f:yield f
    monkeypatch.setattr(io,'win_open',share_all)
    def no_lock(*_):pytest.fail('observer must not touch lock')
    monkeypatch.setattr(io,'project_lock_held',no_lock)
    events=[];reader=eng.Engine(p,events.append,client_id='reader')
    reader.observe_without_disk();d=events[-1]
    assert d['remote_active'] and d['inventory_read_ok'] and not d['stale']
    assert d['current']==snapshot['current'] and d['rates']==snapshot['rates']
    assert d['heartbeat_time']==now-1 and d['estimated_seconds']==2
    assert set(attribute_checks)==set(native_errors)=={'status.json','activity.json'}
    with pytest.raises(OSError,match='Invalid handle'):io.check_components(writer.store.activity)
    reader.observe_without_disk();d=events[-1]
    assert d['remote_reported'] and d['remote_active'] and d['lock_observation'] is None


def test_telemetry_attribute_fallback_refuses_reparse_and_unknown(tmp_path,monkeypatch):
    path=tmp_path/'activity.json';eng.atomic_json(path,{'schema':1})
    real_is_link=io.is_link
    def invalid_handle(part):
        if part==path:
            ex=OSError(22,'Invalid handle');ex.winerror=6;raise ex
        return real_is_link(part)
    monkeypatch.setattr(io,'WINDOWS',True)
    monkeypatch.setattr(io,'is_link',invalid_handle)
    monkeypatch.setattr(io,'telemetry_attributes',lambda _:0x400)
    with pytest.raises(OSError,match='reanálisis'):eng.read_telemetry(path)
    def unavailable(_):raise OSError('Attributes unavailable')
    monkeypatch.setattr(io,'telemetry_attributes',unavailable)
    with pytest.raises(OSError,match='Atributos de ruta'):eng.read_telemetry(path)


def test_priority_changes_reorder_ready_queue_without_interruption(project):
    src,_,p=project
    for name in ('A/a.mov','B/a.mov','C/a.mov'):
        put(src,name,b'example:'+name.encode())
    e=new(p);order=[];original=e.process
    def process(entry):
        order.append(entry.rel)
        original(entry)
        if entry.rel=='A/a.mov':
            # The engine fixture uses a real local temporary destination, not a UNC share.
            # Profile validation is tested separately; update only advisory scheduling here.
            e.profile=replace(e.profile,folder_priorities={'b':2,'c':0})
    e.process=process;ready(e)
    assert order==['A/a.mov','C/a.mov','B/a.mov']
    for name in order:
        assert (p.destination/name).read_bytes()==(src/name).read_bytes()
        assert e.store.get(name)['sha256']==hashlib.sha256((src/name).read_bytes()).hexdigest()


def test_stale_remote_telemetry_with_lock_is_not_live(project):
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    snap=read_json(writer.store.snapshot)
    snap.update(phase='Copiando',host='PC-WRITER',time=time.time()-100,current={'file':'next.mov','phase':'Copiando','bytes':1,'total':10})
    eng.atomic_json(writer.store.snapshot,snap)
    eng.atomic_json(writer.store.activity,snap)
    events=[];reader=eng.Engine(p,events.append,client_id='reader')
    with io.project_lock(writer.store.meta/'lock'):
        reader.observe_without_disk();d=events[-1]
        assert d['remote_delayed'] and d['remote_reported'] and d['stale'] and not d['remote_active']
        assert d['lock_observation'] is None and d['complete']==1 and 'sin actualizar' in d['phase']
        eng.atomic_json(writer.store.activity,{**snap,'time':time.time()})
        reader.observe_without_disk();assert events[-1]['remote_active'] and not events[-1]['remote_delayed']
    eng.atomic_json(writer.store.activity,{**snap,'phase':'Al día','time':time.time()})
    reader.observe_without_disk();assert not events[-1]['remote_active'] and not events[-1]['remote_delayed']


def test_failed_telemetry_keeps_last_remote_state_but_not_live(project,monkeypatch):
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    snap=read_json(writer.store.snapshot);snap.update(phase='Copiando',host='PC-WRITER',time=time.time(),current={'file':'next.mov','phase':'Copiando'})
    eng.atomic_json(writer.store.activity,snap)
    events=[];reader=eng.Engine(p,events.append,client_id='reader')
    with io.project_lock(writer.store.meta/'lock'):
        reader.observe_without_disk();assert events[-1]['remote_active']
        original=eng.read_telemetry
        def fail(path):
            if path.name in ('activity.json','status.json'):raise OSError('SMB read interrupted')
            return original(path)
        monkeypatch.setattr(eng,'read_telemetry',fail)
        reader.observe_without_disk();d=events[-1]
        assert d['remote_delayed'] and d['stale'] and not d['remote_active']
        assert d['current']['file']=='next.mov' and d['complete']==1
        assert not d['inventory_read_ok'] and 'SMB read interrupted' in d['monitor_error']
    reader.observe_without_disk();assert events[-1]['remote_delayed'] and not events[-1]['remote_active']


@pytest.mark.skipif(not io.WINDOWS,reason='native Win32 handles')
def test_native_monitor_read_and_lock_probe(tmp_path):
    path=tmp_path/'status.json';payload=b'x'*300000;path.write_bytes(payload)
    assert io.read_monitor_bytes(path)==payload
    assert io.project_lock_held(path) is False
    with io.project_lock(path):
        assert io.project_lock_held(path) is True
    assert io.project_lock_held(path) is False


def test_stale_heartbeat_only_and_terminal_state(project):
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    snap=read_json(writer.store.snapshot);writer.store.snapshot.unlink()
    snap.update(phase='Copiando',host='PC-WRITER',time=time.time()-100)
    eng.atomic_json(writer.store.activity,snap)
    events=[];reader=eng.Engine(p,events.append,client_id='reader')
    with io.project_lock(writer.store.meta/'lock'):
        reader.observe_without_disk();assert events[-1]['remote_delayed'] and not events[-1]['remote_active']
        # Terminal data is not retained as a live/delayed transfer.
        eng.atomic_json(writer.store.activity,{**snap,'phase':'Al día','time':snap['time']+1})
        reader.observe_without_disk();assert not events[-1]['remote_delayed'] and not events[-1]['remote_active']


def test_local_storage_create_attach_and_volume_guard(project,monkeypatch):
    src,base,_=project
    put(src,'local.mov',b'local destination')
    p=Profile.create(str(src),str(base),stability_seconds=5)
    assert p.destination_base==str(base)
    if io.WINDOWS:
        assert p.destination_volume_id==io.volume_info(base.anchor)['id']
    writer=new(p); ready(writer)
    attached=Profile.from_backup(str(p.destination))
    assert attached.identity==p.identity and attached.destination==p.destination
    assert (p.destination/'local.mov').read_bytes()==b'local destination'
    assert Profile.from_dict(p.to_dict())==p
    # A reassigned local destination is never silently initialized.
    guarded=replace(p,destination_volume_id='expected-volume')
    monkeypatch.setattr(Profile,'destination_binding',staticmethod(lambda _: 'different-volume'))
    put(src,'must-not-copy.mov',b'wrong disk')
    errors=[]; e=new(guarded,errors.append); e.cycle()
    assert 'volumen de destino no coincide' in errors[-1]['message']
    assert not (p.destination/'must-not-copy.mov').exists()


def test_blocked_inventory_read_does_not_block_heartbeat(project,monkeypatch):
    src,_,p=project; put(src,'clip',b'data'); writer=eng.Engine(p,lambda _:None,client_id='writer'); ready(writer)
    snap=read_json(writer.store.snapshot)
    snap.update(phase='Copiando',host='PC-WRITER',time=time.time(),current={'file':'next.mov','bytes':10,'total':100,'speed':5,'phase':'Copiando'})
    eng.atomic_json(writer.store.activity,snap); eng.atomic_json(writer.store.snapshot,snap)
    entered=threading.Event(); release=threading.Event(); calls=[]; original=eng.read_telemetry
    def read(path):
        if path.name=='status.json':
            calls.append(path); entered.set(); assert release.wait(15)
        return original(path)
    monkeypatch.setattr(eng,'read_telemetry',read)
    events=[]; reader=eng.Engine(p,events.append,client_id='reader'); reader._running=True
    try:
        with io.project_lock(writer.store.meta/'lock'):
            deadline=time.monotonic()+8
            while time.monotonic()<deadline:
                reader.observe_without_disk()
                if entered.is_set() and events[-1]['remote_active']: break
                time.sleep(.01)
            else: pytest.fail('Heartbeat was blocked by the inventory')
            assert not events[-1]['inventory_read_ok'] and events[-1]['current']['bytes']==10
            for _ in range(10): reader.observe_without_disk()
            assert len(calls)==1
            release.set()
            deadline=time.monotonic()+8
            while time.monotonic()<deadline:
                reader.observe_without_disk()
                if events[-1]['inventory_read_ok']: break
                time.sleep(.01)
            else: pytest.fail('Inventory did not recover')
            assert events[-1]['remote_active'] and events[-1]['complete']==1
    finally: release.set()


def test_blocked_inventory_publish_does_not_block_copy_and_drains_before_unlock(project,monkeypatch):
    src,_,p=project; data=os.urandom(16384); put(src,'big.mov',data); writer=new(p); writer.cycle()
    writer.seen={k:(sig,time.monotonic()-100) for k,(sig,_) in writer.seen.items()}
    entered=threading.Event(); release=threading.Event(); original=writer._write_telemetry
    def publish(path,snapshot):
        if path==writer.store.snapshot and snapshot['phase'] in eng.LIVE_PHASES:
            entered.set(); assert release.wait(15)
        return original(path,snapshot)
    monkeypatch.setattr(writer,'_write_telemetry',publish)
    # Ensure publication really begins before the copy progresses.
    original_process=writer.process
    def process(entry):
        assert entered.wait(8)
        return original_process(entry)
    monkeypatch.setattr(writer,'process',process)
    thread=threading.Thread(target=writer.cycle,daemon=True); thread.start()
    try:
        assert entered.wait(8)
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            if writer.entries and writer.entries[0].state in eng.DONE: break
            time.sleep(.01)
        else: pytest.fail('Copy was blocked by the inventory publisher')
        assert (p.destination/'big.mov').read_bytes()==data
        assert io.project_lock_held(writer.store.meta/'lock') is True
        assert thread.is_alive()
    finally:
        release.set(); thread.join(10)
    assert not thread.is_alive()
    assert io.project_lock_held(writer.store.meta/'lock') is False
    assert read_json(writer.store.snapshot)['phase']=='Al día'
    assert read_json(writer.store.snapshot)['complete']==1


def test_failed_write_abandons_lease_preserves_error_and_resumes(project,monkeypatch,caplog):
    import errno
    src,_,p=project; data=os.urandom(8192); put(src,'a.mov',data); put(src,'b.mov',b'next')
    writer=new(p); writer.cycle(); writer.seen={k:(sig,time.monotonic()-100) for k,(sig,_) in writer.seen.items()}
    original=eng.Journal.commit; original_flush=eng.flush; failed=False
    def broken_commit(j,index,sha,part):
        nonlocal failed
        original(j,index,sha,part)
        if index==0 and not failed:
            failed=True
            raise OSError(errno.EBADF,'original SMB write error')
    def fail_secondary(f):
        if failed: raise OSError(errno.EINVAL,'secondary flush must not mask original')
        return original_flush(f)
    monkeypatch.setattr(eng.Journal,'commit',broken_commit); monkeypatch.setattr(eng,'flush',fail_secondary)
    writer.cycle(); old_session=writer.session
    assert writer.lease is None and io.project_lock_held(writer.store.meta/'lock') is False
    assert not (p.destination/'a.mov').exists() and not (p.destination/'b.mov').exists()
    assert (writer.store.parts/(eng.key('a.mov')+'.part')).exists()
    assert 'original SMB write error' in caplog.text
    assert 'secondary flush must not mask original' not in caplog.text
    monkeypatch.setattr(eng.Journal,'commit',original); monkeypatch.setattr(eng,'flush',original_flush)
    writer.retries.clear(); writer.cycle()
    assert writer.session!=old_session and writer.last_snapshot['complete']==2
    assert (p.destination/'a.mov').read_bytes()==data and (p.destination/'b.mov').read_bytes()==b'next'
    assert writer.store.get('a.mov')['sha256']==hashlib.sha256(data).hexdigest()


def test_lock_check_failure_is_permanent_for_that_lease(monkeypatch,tmp_path):
    path=tmp_path/'lock'
    with io.project_lock(path) as f:
        lease=eng.Lease(f); original=eng.flush
        def fail(_): raise OSError('invalid SMB lock handle')
        monkeypatch.setattr(eng,'flush',fail)
        with pytest.raises(eng.LeaseLost,match='invalid SMB lock handle'): lease.check(force=True)
        monkeypatch.setattr(eng,'flush',original)
        with pytest.raises(eng.LeaseLost): lease.check(force=True)
        assert lease.lost
    with io.project_lock(path) as f: eng.Lease(f).check(force=True)


def test_stale_terminal_inventory_does_not_probe_occupied_lock(project):
    src,_,p=project;put(src,'clip',b'data');writer=new(p);ready(writer)
    status=read_json(writer.store.snapshot);status.update(time=time.time()-100,phase='Al día')
    eng.atomic_json(writer.store.snapshot,status);writer.store.activity.unlink(missing_ok=True)
    events=[];reader=eng.Engine(p,events.append,client_id='reader')
    with io.project_lock(writer.store.meta/'lock'):
        reader.observe_without_disk()
        assert events[-1]['phase']=='Esperando disco'
        assert not events[-1]['lock_busy'] and not events[-1]['remote_active']
        assert events[-1]['lock_observation'] is None


def test_old_remote_state_is_historical_if_lock_probe_is_unavailable(project,monkeypatch):
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    status=read_json(writer.store.snapshot);status.update(time=time.time()-100,phase='Copiando',current={'file':'next','bytes':10})
    eng.atomic_json(writer.store.activity,status);eng.atomic_json(writer.store.snapshot,status)
    monkeypatch.setattr(io,'project_lock_held',lambda _:None)
    events=[];reader=eng.Engine(p,events.append,client_id='reader');reader.observe_without_disk()
    assert events[-1]['phase']=='Actividad remota sin actualizar: Copiando'
    assert events[-1]['stale'] and not events[-1]['remote_active']
    assert events[-1]['current']['bytes']==10


def test_late_heartbeat_response_does_not_confirm_live_activity(project,monkeypatch):
    src,_,p=project;put(src,'clip',b'data');writer=eng.Engine(p,lambda _:None,client_id='writer');ready(writer)
    status=read_json(writer.store.snapshot);status.update(time=time.time()-100,phase='Copiando')
    eng.atomic_json(writer.store.activity,status);eng.atomic_json(writer.store.snapshot,status)
    events=[];reader=eng.Engine(p,events.append,client_id='reader');original=reader._observe
    def observe(kind,path,read,interval=2.,max_age=10.):
        if kind=='heartbeat':
            return eng.Observation({**status,'time':time.time()},completed=time.monotonic(),duration=68.)
        return original(kind,path,read,interval,max_age)
    monkeypatch.setattr(reader,'_observe',observe)
    with io.project_lock(writer.store.meta/'lock'):
        reader.observe_without_disk()
        assert not events[-1]['remote_active'] and events[-1]['remote_delayed']
        assert 'lectura lenta' in events[-1]['monitor_error']


def test_failed_scan_preserves_previous_shared_inventory(project,monkeypatch):
    src,_,p=project;put(src,'clip',b'data');writer=new(p);ready(writer)
    previous=writer.store.snapshot.read_bytes()
    def fail(*args): raise OSError('NAS lost during reconciliation')
    monkeypatch.setattr(writer.store,'load_catalog',fail)
    writer.cycle()
    assert writer.store.snapshot.read_bytes()==previous
    assert writer.lease is None and not writer._reconciling
    assert io.project_lock_held(writer.store.meta/'lock') is False


def test_destination_overlap_rejected(project):
    src,_,p=project;put(src,'clip',b'data');events=[]
    e=new(replace(p,destination_base=str(src)),events.append);e.cycle()
    assert 'solapan' in events[-1]['message'] and not (src/(p.folder_name+'_BACKUP')).exists()


def test_retroactive_moved_file_without_second_upload(project,monkeypatch):
    from backup_desk.metrics import inventory_only
    src,_,p=project; f=put(src,'MAKING_OF/clip.mov',b'unique content'); writer=new(p); ready(writer)
    moved=src/'MAKING_OF/DIA_1/clip.mov';moved.parent.mkdir();f.rename(moved)
    monkeypatch.setattr(writer,'copy_file',lambda *a,**k:pytest.fail('Reupload'))
    ready(writer)
    plan=writer.last_snapshot['reconciliation']
    assert not plan['moves'] and plan['completed_moves'][0]['old']=='MAKING_OF/clip.mov'
    assert not inventory_only(writer.last_snapshot)
    assert writer.entries[0].state=='Verificado'
    assert not (p.destination/'MAKING_OF/clip.mov').exists()
    assert (p.destination/'MAKING_OF/DIA_1/clip.mov').read_bytes()==b'unique content'
    assert writer.store.get('MAKING_OF/clip.mov') is None
    assert writer.store.get('MAKING_OF/DIA_1/clip.mov')['sha256']==hashlib.sha256(b'unique content').hexdigest()


def test_shared_ignore_retroactive_and_inclusion_override(project):
    from backup_desk.policy import Policy,save_policy
    from backup_desk.metrics import inventory_only
    src,_,p=project; put(src,'old.xml',b'previous backup');writer=new(p);ready(writer)
    (src/'old.xml').unlink()
    put(src,'.gitignore',b'cache/\n')
    put(src,'cache/keep.xml',b'include')
    put(src,'cache/drop.mov',b'exclude')
    with io.project_lock(writer.store.meta/'lock') as lock:
        lease=eng.Lease(lock)
        save_policy(writer.store.meta,p.identity,Policy(respect_gitignore=True,bckignore='*.xml\n!/cache/keep.xml'),lambda:lease.check(force=True),expected=Policy())
    ready(writer)
    assert (p.destination/'old.xml').exists() and 'old.xml' in writer.last_snapshot['excluded_paths']
    assert not inventory_only(writer.last_snapshot)
    assert (p.destination/'cache/keep.xml').read_bytes()==b'include'
    assert not (p.destination/'cache/drop.mov').exists()
    assert Profile.from_backup(str(p.destination)).identity==p.identity


def test_move_duplicate_already_published_by_old_version(project,monkeypatch):
    src,_,p=project; f=put(src,'old/clip.mov',b'unique content'); w=new(p); ready(w)
    dest=src/'new/clip.mov'; dest.parent.mkdir(); f.rename(dest)
    # Model an earlier version having published and registered the duplicate.
    duplicate=put(p.destination,'new/clip.mov',dest.read_bytes())
    st=dest.stat(); w.store.save(eng.Entry('new/clip.mov',st.st_size,st.st_mtime_ns),duplicate,hashlib.sha256(dest.read_bytes()).hexdigest())
    monkeypatch.setattr(w,'copy_file',lambda *a,**k:pytest.fail('Reupload'))
    ready(w)
    assert not (p.destination/'old/clip.mov').exists()
    assert duplicate.read_bytes()==b'unique content'
    assert w.store.get('old/clip.mov') is None
    history=list((w.store.meta/'moves/history').glob('*.json')); assert len(history)==1
    rec=read_json(history[0]); assert rec['duplicate']
    assert rec['recovery_copy'] is None and rec['duplicate_cleanup']
    assert not list((w.store.meta/'moves/duplicates').rglob('*.mov'))
    assert read_json(w.store.meta/'project.json')['schema']==2


@pytest.mark.parametrize('point',['rename','new_record','history'])
def test_move_recovery_after_interruption(project,monkeypatch,point):
    from backup_desk import moves
    src,_,p=project; f=put(src,'old.mov',b'unique content'); w=new(p); ready(w)
    f.rename(src/'new.mov')
    w.cycle(); w.seen={k:(s,time.monotonic()-100) for k,(s,t) in w.seen.items()}
    with monkeypatch.context() as m:
        if point=='rename':
            original=io.publish_no_replace
            def fail(a,b):
                original(a,b)
                if b==p.destination/'new.mov': raise OSError('lost after rename')
            m.setattr(io,'publish_no_replace',fail)
        elif point=='new_record':
            original=eng.Store.save
            def fail(self,*a,**kw):
                result=original(self,*a,**kw)
                if a[0].rel=='new.mov': raise OSError('lost after manifest')
                return result
            m.setattr(eng.Store,'save',fail)
        else:
            original=moves.atomic_json
            def fail(path,*a,**kw):
                if path.parent.name=='history': raise OSError('lost before history')
                return original(path,*a,**kw)
            m.setattr(moves,'atomic_json',fail)
        w.cycle()
    pending=w.store.meta/'moves/pending.json'
    assert pending.exists() and (p.destination/'new.mov').read_bytes()==b'unique content'
    assert not (p.destination/'old.mov').exists()
    other=new(p); monkeypatch.setattr(other,'copy_file',lambda *a,**k:pytest.fail('Reupload'))
    ready(other)
    assert not pending.exists() and other.store.get('old.mov') is None
    assert other.store.get('new.mov')['sha256']==hashlib.sha256(b'unique content').hexdigest()
    assert len(list((other.store.meta/'moves/history').glob('*.json')))==1


@pytest.mark.parametrize('mode',['corrupt','collision','ambiguous'])
def test_unsafe_move_keeps_original(project,monkeypatch,mode):
    src,_,p=project; f=put(src,'old.mov',b'abc'); w=new(p); ready(w); f.rename(src/'new.mov')
    if mode=='corrupt': (p.destination/'old.mov').write_bytes(b'bad')
    if mode=='collision': put(p.destination,'new.mov',b'bad')
    if mode=='ambiguous': put(src,'new2.mov',b'abc')
    monkeypatch.setattr(w,'copy_file',lambda *a,**k:pytest.fail('Reupload'))
    ready(w)
    assert (p.destination/'old.mov').exists() and w.store.get('old.mov') is not None
    assert w.last_snapshot['reconciliation']['moves']
    assert not (w.store.meta/'moves/pending.json').exists()
    if mode=='collision': assert (p.destination/'new.mov').read_bytes()==b'bad'


def test_move_matching_partial_reclaimed_and_no_repeat(project,monkeypatch):
    src,_,p=project; f=put(src,'old.mov',b'abcdef'); w=new(p); ready(w); f.rename(src/'new.mov')
    part=put(w.store.parts,eng.key('new.mov')+'.part',b'abc')
    hints=put(w.store.parts,eng.key('new.mov')+'.checkpoints',b'old hints')
    monkeypatch.setattr(w,'copy_file',lambda *a,**k:pytest.fail('Reupload'))
    ready(w); ready(w)
    assert (p.destination/'new.mov').read_bytes()==b'abcdef'
    assert not part.exists() and not hints.exists()
    assert len(list((w.store.meta/'moves/history').glob('*.json')))==1
    assert not w.last_snapshot['reconciliation']['moves']


def test_move_disabled_keeps_previous_path(project):
    from backup_desk.policy import Policy,save_policy
    src,_,p=project; f=put(src,'old.mov',b'abc'); w=new(p); ready(w); f.rename(src/'new.mov')
    with io.project_lock(w.store.meta/'lock') as lock:
        lease=eng.Lease(lock)
        save_policy(w.store.meta,p.identity,Policy(detect_moves=False),lambda:lease.check(force=True),expected=Policy())
    ready(w)
    assert (p.destination/'old.mov').read_bytes()==(p.destination/'new.mov').read_bytes()==b'abc'
    assert not (w.store.meta/'moves/pending.json').exists()

# Phase C: shared lifecycle policy and manual resolution, using real local files.
def configure_policy(w, **changes):
    from backup_desk.policy import load_policy,save_policy,policy_revision
    with io.project_lock(w.store.meta/'lock') as lock:
        lease=eng.Lease(lock); marker=read_json(w.store.meta/'project.json')
        old=load_policy(w.store.meta,marker,w.profile.identity)
        save_policy(w.store.meta,w.profile.identity,replace(old,**changes),lambda:lease.check(force=True),expected=old,expected_revision=policy_revision(marker))


def choose_action(w,rel,action):
    from backup_desk.actions import submit_decision
    row=next(r for r in w.last_snapshot['conflict_rows'] if r['rel']==rel)
    with io.project_lock(w.store.meta/'lock') as lock:
        lease=eng.Lease(lock)
        submit_decision(w.store,w.profile.identity,row,action,lambda:lease.check(force=True))
    return row


def test_deleted_retroactive_policy_transitions(project):
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); f.unlink(); w.cycle()
    row=w.last_snapshot['conflict_rows'][0]; assert row['kind']=='deleted' and row['editable'] and row['action']=='pending'
    configure_policy(w,deleted='keep'); w.cycle()
    row=w.last_snapshot['conflict_rows'][0]; assert not row['editable'] and row['state']=='kept'
    configure_policy(w,deleted='ask'); w.cycle(); assert w.last_snapshot['conflict_rows'][0]['editable']
    configure_policy(w,deleted='delete'); w.cycle()
    assert not (p.destination/'old.xml').exists() and w.store.get('old.xml') is None
    assert not w.last_snapshot['conflict_rows'] and not (w.store.meta/'operations/pending.json').exists()
    assert len(list((w.store.meta/'operations/history').glob('*.json')))==1


def test_manual_keep_persistent_but_policy_revision_invalidates(project):
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); f.unlink(); w.cycle()
    choose_action(w,'old.xml','keep'); other=new(p); other.cycle()
    assert not other.last_snapshot['conflict_rows'] and (p.destination/'old.xml').exists()
    configure_policy(other,deleted='keep'); other.cycle(); assert not other.last_snapshot['conflict_rows'][0]['editable']
    configure_policy(other,deleted='ask'); other.cycle(); assert other.last_snapshot['conflict_rows'][0]['action']=='pending'


def test_old_manual_delete_not_applied_after_source_reappears(project):
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); f.unlink(); w.cycle()
    choose_action(w,'old.xml','delete'); put(src,'old.xml',b'new data'); ready(w)
    assert (p.destination/'old.xml').read_bytes()==b'abc'
    assert w.store.get('old.xml')['conflict']


def test_delete_policy_does_not_remove_ignored_or_incomplete_scan(project):
    src,_,p=project; f=put(src,'old.xml',b'abc'); g=put(src,'other.mov',b'different'); w=new(p); ready(w)
    configure_policy(w,deleted='delete',bckignore='*.xml'); f.unlink(); g.unlink()
    # A non-regular source prevents treating an incomplete scan as deletion.
    try: (src/'link').symlink_to(src.parent/'missing')
    except OSError: pytest.skip('Symlinks not available')
    w.cycle(); assert (p.destination/'other.mov').exists()
    (src/'link').unlink(); w.cycle(); assert not (p.destination/'other.mov').exists()
    assert (p.destination/'old.xml').exists() and not w.last_snapshot['conflict_rows']


def test_delete_policy_prioritizes_moves(project):
    src,_,p=project; f=put(src,'old.mov',b'abc'); w=new(p); ready(w)
    configure_policy(w,deleted='delete'); f.rename(src/'new.mov'); ready(w)
    assert (p.destination/'new.mov').read_bytes()==b'abc' and not (p.destination/'old.mov').exists()
    assert not list((w.store.meta/'operations/history').glob('*.json'))


def test_replace_policy_retroactive_variant(project):
    src,_,p=project; put(src,'x.mov',b'old'); w=new(p); ready(w); put(src,'x.mov',b'newer'); ready(w)
    r=w.store.get('x.mov'); assert r['conflict']; assert w.last_snapshot['conflict_rows'][0]['state']=='kept'
    configure_policy(w,modified='replace'); ready(w)
    assert (p.destination/'x.mov').read_bytes()==b'newer' and not w.store.get('x.mov')['conflict']
    assert not w.last_snapshot['conflict_rows'] and not (p.destination/r['target']).exists()


def test_modified_manual_policy_and_both_resolution(project):
    src,_,p=project; put(src,'x.mov',b'old'); w=new(p); ready(w)
    configure_policy(w,modified='ask'); put(src,'x.mov',b'new data'); ready(w)
    assert w.entries[0].state=='Conflicto pendiente' and w.last_snapshot['conflict_rows'][0]['editable']
    choose_action(w,'x.mov','keep_both'); ready(w)
    assert w.store.get('x.mov')['conflict'] and not w.last_snapshot['conflict_rows']
    other=new(p); ready(other); assert not other.last_snapshot['conflict_rows']
    configure_policy(other,modified='keep_both'); ready(other)
    assert other.last_snapshot['conflict_rows'][0]['state']=='kept'


def test_replace_refuses_untracked_primary(project):
    src,_,p=project; put(src,'seed',b'a'); w=new(p); ready(w)
    configure_policy(w,modified='replace'); put(src,'x.mov',b'new'); put(p.destination,'x.mov',b'unknown'); ready(w)
    assert (p.destination/'x.mov').read_bytes()==b'unknown'
    assert next(r for r in w.last_snapshot['conflict_rows'] if r['rel']=='x.mov')['state']=='blocked'


@pytest.mark.parametrize('point',['stash','manifest','history','cleanup'])
@pytest.mark.parametrize('kind',['delete','replace'])
def test_lifecycle_recovery_after_interruption(project,monkeypatch,kind,point):
    from backup_desk import actions
    src,_,p=project; f=put(src,'x.mov',b'old'); w=new(p); ready(w)
    if kind=='delete': f.unlink(); configure_policy(w,deleted='delete')
    else: f.write_bytes(b'new data'); configure_policy(w,modified='replace'); w.cycle()
    triggered=[]
    with monkeypatch.context() as m:
        if point=='stash':
            orig=actions.io.publish_no_replace
            def fail(a,b):
                orig(a,b)
                if 'recovery' in b.parts and not triggered: triggered.append(True); raise OSError('disconnect after stash')
            m.setattr(actions.io,'publish_no_replace',fail)
        elif point=='manifest':
            orig=actions.atomic_json
            def fail(path,data,**kw):
                if path.parent.name=='history' and not triggered: triggered.append(True); raise OSError('disconnect before history')
                return orig(path,data,**kw)
            m.setattr(actions,'atomic_json',fail)
        elif point=='history':
            orig=actions.atomic_json
            def fail(path,data,**kw):
                orig(path,data,**kw)
                if path.parent.name=='history' and not triggered: triggered.append(True); raise OSError('disconnect after history')
            m.setattr(actions,'atomic_json',fail)
        else:
            orig=Path.unlink
            def fail(path,*args,**kw):
                orig(path,*args,**kw)
                if 'recovery' in path.parts and not triggered: triggered.append(True); raise OSError('disconnect after cleanup')
            m.setattr(Path,'unlink',fail)
        if kind=='replace': w.seen={k:(s,time.monotonic()-100) for k,(s,t) in w.seen.items()}
        w.cycle()
    assert triggered and (w.store.meta/'operations/pending.json').exists()
    other=new(p); ready(other)
    assert not (w.store.meta/'operations/pending.json').exists()
    if kind=='delete': assert not (p.destination/'x.mov').exists() and other.store.get('x.mov') is None
    else: assert (p.destination/'x.mov').read_bytes()==b'new data' and not other.store.get('x.mov')['conflict']
    assert len(list((w.store.meta/'operations/history').glob('*.json')))==1


def test_manual_delete_executes_under_new_client(project):
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); f.unlink(); w.cycle()
    choose_action(w,'old.xml','delete'); other=new(p); other.cycle()
    assert not (p.destination/'old.xml').exists() and other.store.get('old.xml') is None
    assert not other.last_snapshot['conflict_rows']


def test_delete_refuses_changed_destination(project):
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); f.unlink(); w.cycle()
    choose_action(w,'old.xml','delete'); put(p.destination,'old.xml',b'xyz'); w.cycle()
    assert (p.destination/'old.xml').read_bytes()==b'xyz' and w.store.get('old.xml') is not None
    assert w.last_snapshot['conflict_rows'][0]['state']=='blocked'


def test_manual_delete_invalidated_after_reappearance(project):
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); sig=f.stat(); f.unlink(); w.cycle()
    choose_action(w,'old.xml','keep'); f.write_bytes(b'abc'); os.utime(f,ns=(sig.st_atime_ns,sig.st_mtime_ns)); w.cycle(); f.unlink(); w.cycle()
    assert w.last_snapshot['conflict_rows'][0]['action']=='pending'


def test_ask_modified_timestamp_only_adopts_same_content(project):
    src,_,p=project; f=put(src,'x.mov',b'abc'); w=new(p); ready(w); configure_policy(w,modified='ask')
    sig=f.stat(); os.utime(f,ns=(sig.st_atime_ns,sig.st_mtime_ns+2_000_000_000)); ready(w)
    assert w.entries[0].state=='Verificado' and not w.last_snapshot['conflict_rows']


def test_delete_version_history_requires_review(project):
    src,_,p=project; f=put(src,'x.mov',b'old'); w=new(p); ready(w); f.write_bytes(b'new data'); ready(w)
    r=w.store.get('x.mov'); f.unlink(); configure_policy(w,deleted='delete'); w.cycle()
    assert (p.destination/'x.mov').read_bytes()==b'old' and (p.destination/r['target']).read_bytes()==b'new data'
    assert w.last_snapshot['conflict_rows'][0]['state']=='blocked'

# Phase D: asynchronous UI intent handoff to the engine holding the project lock.
def test_ui_request_can_be_sent_while_writer_holds_lock(project):
    from backup_desk import requests
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); f.unlink(); w.cycle()
    row=w.last_snapshot['conflict_rows'][0]
    with io.project_lock(w.store.meta/'lock'):
        ident=requests.enqueue(p,'decisions',[{**row,'action':'delete'}],row['revision'])
        assert (p.destination/'old.xml').exists() and requests.result_for(p,ident) is None
    other=new(replace(p,id='observer-turned-writer')); other.cycle()
    assert not (p.destination/'old.xml').exists()
    assert requests.result_for(p,ident)['ok'] and not requests.pending(other.store)
    assert not other.last_snapshot['conflict_rows']


def test_ui_policy_request_applies_retroactively(project):
    from backup_desk import requests
    from dataclasses import asdict
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); f.unlink(); w.cycle()
    policy,rev,exists=requests.current_policy(p); assert exists
    ident=requests.enqueue(p,'policy',asdict(replace(policy,deleted='keep')),rev)
    assert w.last_snapshot['conflict_rows'][0]['editable']
    w.cycle(); row=w.last_snapshot['conflict_rows'][0]
    assert row['state']=='kept' and not row['editable'] and requests.result_for(p,ident)['ok']
    policy,rev,_=requests.current_policy(p)
    ident=requests.enqueue(p,'policy',asdict(replace(policy,deleted='delete')),rev)
    w.cycle(); assert not (p.destination/'old.xml').exists() and requests.result_for(p,ident)['ok']


def test_ui_decision_request_cannot_authorize_changed_source(project):
    from backup_desk import requests
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); f.unlink(); w.cycle()
    row=w.last_snapshot['conflict_rows'][0]
    ident=requests.enqueue(p,'decisions',[{**row,'action':'delete'}],row['revision'])
    put(src,'old.xml',b'new data');w.cycle()
    assert (p.destination/'old.xml').read_bytes()==b'abc'
    receipt=requests.result_for(p,ident)
    assert receipt['accepted'] and receipt['stage']=='reconciled' and not receipt['ok']
    assert receipt['obsolete']==['old.xml'] # registration cannot be mistaken for execution
    assert not list((w.store.meta/'decisions').glob('*.json'))


def test_ui_policy_request_conflicting_revision_is_rejected(project):
    from backup_desk import requests
    from dataclasses import asdict
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); f.unlink(); w.cycle()
    policy,rev,_=requests.current_policy(p)
    ident=requests.enqueue(p,'policy',asdict(replace(policy,deleted='delete')),rev)
    configure_policy(w,deleted='keep'); w.cycle()
    assert not requests.result_for(p,ident)['ok']
    assert (p.destination/'old.xml').exists() and not w.last_snapshot['conflict_rows'][0]['editable']


def test_new_ui_policy_does_not_override_existing(project):
    from backup_desk import requests
    from backup_desk.policy import Policy
    src,_,p=project; put(src,'ignored.xml',b'abc')
    requests.initialize_policy(p,Policy(bckignore='*.xml'))
    policy,_,exists=requests.current_policy(p);assert exists and policy.bckignore=='*.xml'
    with pytest.raises(ValueError):requests.initialize_policy(p,Policy(deleted='delete'))
    w=new(p);ready(w);assert not (p.destination/'ignored.xml').exists()
    assert not w.entries and w.last_snapshot['files']==0
    assert w.last_snapshot['policy']['bckignore']=='*.xml'


def test_ui_request_replay_after_receipt_does_not_change_policy(project,monkeypatch):
    from backup_desk import requests
    from dataclasses import asdict
    src,_,p=project;put(src,'x',b'x');w=new(p);ready(w)
    policy,rev,_=requests.current_policy(p)
    ident=requests.enqueue(p,'policy',asdict(replace(policy,deleted='keep')),rev)
    request=requests.pending(w.store)[0]; data=request.read_bytes()
    w.cycle();assert requests.result_for(p,ident)['ok'];saved_rev=requests.current_policy(p)[1]
    request.write_bytes(data);w.cycle()
    assert requests.current_policy(p)[1]==saved_rev and not request.exists()


def test_ui_request_rejects_noneditable_and_duplicate_rows(project):
    from backup_desk import requests
    src,_,p=project; f=put(src,'x',b'x');w=new(p);ready(w);f.unlink();w.cycle();row=w.last_snapshot['conflict_rows'][0]
    with pytest.raises(ValueError):requests.enqueue(p,'decisions',[{**row,'editable':False,'action':'delete'}],row['revision'])
    with pytest.raises(ValueError):requests.enqueue(p,'decisions',[{**row,'action':'delete'}]*2,row['revision'])
    assert not requests.pending(w.store)


def test_ui_policy_request_recovers_after_commit_before_receipt(project,monkeypatch):
    from backup_desk import requests
    from dataclasses import asdict
    src,_,p=project; f=put(src,'old.xml',b'abc');w=new(p);ready(w);f.unlink();w.cycle()
    policy,rev,_=requests.current_policy(p)
    ident=requests.enqueue(p,'policy',asdict(replace(policy,deleted='keep')),rev)
    original=requests.atomic_json
    def fail_receipt(path,*args,**kw):
        if path.parent.name=='results':raise OSError('simulated connection loss after marker commit')
        return original(path,*args,**kw)
    monkeypatch.setattr(requests,'atomic_json',fail_receipt);w.cycle()
    assert requests.current_policy(p)[1]==ident and requests.result_for(p,ident) is None
    assert requests.pending(w.store)
    monkeypatch.setattr(requests,'atomic_json',original);w.cycle()
    assert requests.result_for(p,ident)['ok'] and not requests.pending(w.store)
    assert not w.last_snapshot['conflict_rows'][0]['editable'] and (p.destination/'old.xml').exists()


def test_invalid_regex_in_ui_policy_is_a_validation_error(project):
    from backup_desk import requests
    from backup_desk.policy import Policy
    from dataclasses import asdict
    src,_,p=project; put(src,'x',b'x');w=new(p);ready(w)
    policy,rev,_=requests.current_policy(p)
    with pytest.raises(ValueError):requests.enqueue(p,'policy',asdict(replace(policy,bckignore='[z-a]')),rev)
    assert not requests.pending(w.store) and requests.current_policy(p)[0]==Policy()


def test_move_mismatched_partial_retained(project):
    src,_,p=project; f=put(src,'old.mov',b'abcdef'); w=new(p); ready(w); f.rename(src/'new.mov')
    part=put(w.store.parts,eng.key('new.mov')+'.part',b'xyz')
    hints=put(w.store.parts,eng.key('new.mov')+'.checkpoints',b'other hints')
    ready(w)
    assert (p.destination/'new.mov').read_bytes()==b'abcdef'
    assert part.read_bytes()==b'xyz' and hints.read_bytes()==b'other hints'


def test_move_cleanup_retries_after_duplicate_unlink(project,monkeypatch):
    from backup_desk import moves
    src,_,p=project; f=put(src,'old/clip.mov',b'unique content'); w=new(p); ready(w)
    dest=src/'new/clip.mov'; dest.parent.mkdir(); f.rename(dest)
    f.parent.rmdir()
    duplicate=put(p.destination,'new/clip.mov',dest.read_bytes())
    st=dest.stat(); w.store.save(eng.Entry('new/clip.mov',st.st_size,st.st_mtime_ns),duplicate,hashlib.sha256(dest.read_bytes()).hexdigest())
    original=moves.MoveExecutor._remove_verified
    def fail(self,*args):
        original(self,*args)
        raise OSError('disconnect after duplicate cleanup')
    with monkeypatch.context() as m:
        m.setattr(moves.MoveExecutor,'_remove_verified',fail)
        ready(w)
    assert (w.store.meta/'moves/pending.json').exists()
    other=new(p); ready(other)
    assert not (w.store.meta/'moves/pending.json').exists()
    assert duplicate.read_bytes()==b'unique content'
    assert not (p.destination/'old').exists()
    assert len(list((w.store.meta/'moves/history').glob('*.json')))==1


def test_case_only_rename_is_visible_without_reupload(project,monkeypatch):
    src,_,p=project; f=put(src,'CLIP.mov',b'abc'); w=new(p); ready(w)
    intermediate=src/'intermediate.mov'; f.rename(intermediate); intermediate.rename(src/'clip.mov')
    monkeypatch.setattr(w,'copy_file',lambda *a,**k:pytest.fail('Reupload'))
    ready(w)
    assert w.store.get('CLIP.mov')['rel']=='CLIP.mov'
    assert (p.destination/'CLIP.mov').read_bytes()==b'abc'
    assert any(g.get('case_only') for g in w.last_snapshot['reconciliation']['moves'])
    assert not w.last_snapshot['reconciliation']['deleted']


def test_duplicate_cleanup_refuses_if_committed_target_changed(project,monkeypatch):
    from backup_desk import moves
    src,_,p=project; f=put(src,'old.mov',b'unique content'); w=new(p); ready(w)
    dest=src/'new.mov'; f.rename(dest)
    duplicate=put(p.destination,'new.mov',dest.read_bytes())
    st=dest.stat(); w.store.save(eng.Entry('new.mov',st.st_size,st.st_mtime_ns),duplicate,hashlib.sha256(dest.read_bytes()).hexdigest())
    def fail(*args): raise OSError('disconnect before cleanup')
    with monkeypatch.context() as m:
        m.setattr(moves.MoveExecutor,'_remove_verified',fail)
        ready(w)
    pending=w.store.meta/'moves/pending.json'; assert pending.exists()
    stash=next((w.store.meta/'moves/duplicates').rglob('*.mov'))
    duplicate.write_bytes(b'changed content')
    ready(new(p))
    assert pending.exists() and stash.read_bytes()==b'unique content'
    assert duplicate.read_bytes()==b'changed content'


def test_move_cleanup_keeps_source_empty_directory(project):
    src,_,p=project; f=put(src,'old/clip.mov',b'abc'); w=new(p); ready(w)
    f.rename(src/'new.mov'); ready(w)
    assert (p.destination/'old').is_dir()
    assert (p.destination/'new.mov').read_bytes()==b'abc'


def test_release_reconciles_legacy_project_then_applies_observer_policy(project,monkeypatch):
    from backup_desk import requests
    from dataclasses import asdict
    src,_,p=project
    clip=put(src,'MAKING_OF/clip.mov',b'camera original')
    gone=put(src,'VIDEO/unused.xml',b'xml')
    ignored=put(src,'VIDEO/temporary.tmp',b'auxiliary data')
    first=new(p); ready(first)
    assert read_json(first.store.meta/'project.json')['schema']==1
    target=src/'MAKING_OF/DIA_1/clip.mov'; target.parent.mkdir(); clip.rename(target)
    gone.unlink(); ignored.unlink()
    second=new(replace(p,id='new-client'))
    monkeypatch.setattr(second,'copy_file',lambda *a,**k:pytest.fail('Unexpected reupload'))
    ready(second)
    assert (p.destination/'MAKING_OF/DIA_1/clip.mov').read_bytes()==b'camera original'
    assert not (p.destination/'MAKING_OF/clip.mov').exists()
    assert read_json(second.store.meta/'project.json')['schema']==2
    assert {r['rel'] for r in second.last_snapshot['conflict_rows']}=={'VIDEO/unused.xml','VIDEO/temporary.tmp'}
    policy,rev,_=requests.current_policy(p)
    ident=requests.enqueue(p,'policy',asdict(replace(policy,deleted='keep',bckignore='*.tmp')),rev)
    second.cycle(); assert requests.result_for(p,ident)['ok']
    rows=second.last_snapshot['conflict_rows']; assert len(rows)==1 and rows[0]['rel']=='VIDEO/unused.xml' and not rows[0]['editable']
    policy,rev,_=requests.current_policy(p)
    ident=requests.enqueue(p,'policy',asdict(replace(policy,deleted='delete')),rev)
    second.cycle(); assert requests.result_for(p,ident)['ok']
    assert not (p.destination/'VIDEO/unused.xml').exists()
    assert (p.destination/'VIDEO/temporary.tmp').read_bytes()==b'auxiliary data'
    assert not second.last_snapshot['conflict_rows']


# 1.5.1: shared request acknowledgement is distinct from confirmed inventory.
def test_request_stays_locked_until_reconciled_inventory_is_published(project,monkeypatch):
    from backup_desk import requests
    src,_,p=project; f=put(src,'old.xml',b'abc'); w=new(p); ready(w); f.unlink(); w.cycle()
    row=w.last_snapshot['conflict_rows'][0]; previous=read_json(w.store.snapshot)
    ident=requests.enqueue(p,'decisions',[{**row,'action':'delete'}],row['revision'])
    active=requests.monitor(p,[ident])['active']; assert active[0]['stage']=='queued'
    original=w._write_telemetry
    def fail_inventory(path,data):
        if path==w.store.snapshot and ident in data.get('request_confirmations',{}):raise OSError('simulated publication interruption')
        return original(path,data)
    monkeypatch.setattr(w,'_write_telemetry',fail_inventory); w.cycle()
    assert not (p.destination/'old.xml').exists()
    receipt=requests.result_for(p,ident);assert receipt['stage']=='reconciled'
    assert requests.pending(w.store) and requests.monitor(p,[ident])['active'][0]['stage']=='reconciled'
    assert not requests.confirmed_in_inventory(previous,receipt,active[0])
    with pytest.raises(ValueError,match='solicitud compartida'):
        requests.enqueue(p,'decisions',[{**row,'action':'keep'}],row['revision'])
    # A new writer may recover, publish the confirmation and remove the inbox.
    other=new(replace(p,id='new-writer'));other.cycle()
    snap=read_json(other.store.snapshot)
    assert ident in snap['request_confirmations'] and not requests.pending(other.store)
    assert requests.confirmed_in_inventory(snap,receipt,active[0])
    with pytest.raises(ValueError,match='conflicto ya ha cambiado'):
        requests.enqueue(p,'decisions',[{**row,'action':'keep'}],row['revision'])


def test_queued_requests_are_visible_and_serialized(project):
    from backup_desk import requests
    from dataclasses import asdict
    src,_,p=project;put(src,'a.xml',b'a');w=new(p);ready(w)
    policy,rev,_=requests.current_policy(p);desired=asdict(replace(policy,deleted='keep'))
    ident=requests.enqueue(p,'policy',desired,rev)
    observed=requests.monitor(replace(p,id='observer'))['active']
    assert observed[0]['id']==ident and observed[0]['payload']==desired
    assert observed[0]['stage']=='queued' and requests.current_policy(p)[0]==policy
    with pytest.raises(ValueError,match='solicitud compartida'):
        requests.enqueue(p,'policy',asdict(replace(policy,deleted='delete')),rev)
    w.cycle();assert requests.result_for(p,ident)['stage']=='reconciled'
    assert not requests.monitor(p,[ident])['active']
    assert requests.confirmed_in_inventory(read_json(w.store.snapshot),requests.result_for(p,ident),observed[0])


def test_requested_actions_are_preserved_while_waiting_for_new_inventory(project):
    from backup_desk import requests
    src,_,p=project;f=put(src,'old.xml',b'abc');w=new(p);ready(w);f.unlink();w.cycle()
    row=w.last_snapshot['conflict_rows'][0];wanted={**row,'action':'delete'}
    req={'kind':'decisions','payload':[wanted],'stage':'queued'}
    for stage,expected in [('sending','sending'),('queued','queued'),('registered','applying'),('reconciled','confirming')]:
        req['stage']=stage;display=requests.overlay_conflicts([row],[req])[0]
        assert display['action']=='delete' and display['state']==expected and row['action']=='pending'
    # Do not overlay a new discrepancy with a different token.
    assert requests.overlay_conflicts([{**row,'token':'a'*64}],[req])[0]['action']=='pending'
    assert not requests.confirmed_in_inventory(w.last_snapshot,{'id':'x','stage':'registered'},req)


def test_project_marker_transient_read_retry(project,monkeypatch):
    import errno
    src,_,p=project;put(src,'a',b'a');w=new(p);ready(w)
    original=eng.read_json;attempts=[]
    def flaky(path,*a,**kw):
        if path.name=='project.json' and not attempts:
            attempts.append(1);raise OSError(errno.EINVAL,'simulated transient descriptor failure')
        return original(path,*a,**kw)
    monkeypatch.setattr(eng,'read_json',flaky);w.cycle()
    assert attempts and w.last_snapshot['source_inventory_complete']
    assert (p.destination/'a').read_bytes()==b'a'


def test_idle_writer_notices_remote_policy_without_source_change(project):
    from backup_desk import requests
    from dataclasses import asdict
    src,_,p=project;put(src,'a',b'a');w=new(p);ready(w)
    initial_scan=w.last_scan;worker=threading.Thread(target=w.run,daemon=True);worker.start()
    try:
        deadline=time.monotonic()+12
        while time.monotonic()<deadline and not (w.last_scan>initial_scan and w.phase=='Al día'):time.sleep(.03)
        assert w.last_scan>initial_scan and w.phase=='Al día'
        policy,rev,_=requests.current_policy(p)
        ident=requests.enqueue(p,'policy',asdict(replace(policy,deleted='keep')),rev)
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            receipt=requests.result_for(p,ident)
            if receipt and receipt.get('stage')=='reconciled' and not requests.pending(w.store):break
            time.sleep(.05)
        else:pytest.fail('Idle writer did not wake for remote policy request')
        assert requests.current_policy(p)[0].deleted=='keep'
    finally:
        w.stop.set();w.wake_reconciliation.set();w.wake_discovery.set();worker.join(5)


def test_transient_marker_read_does_not_initialize_missing_marker(project,monkeypatch):
    import errno
    src,_,p=project;put(src,'a',b'a');w=new(p);ready(w)
    marker=w.store.meta/'project.json';saved=marker.read_bytes();original=eng.read_json;attempts=[]
    def ambiguous(path,*a,**kw):
        if path==marker:
            attempts.append(1)
            if len(attempts)==1:raise OSError(errno.EINVAL,'simulated transient descriptor failure')
            return None
        return original(path,*a,**kw)
    monkeypatch.setattr(eng,'read_json',ambiguous);w.cycle()
    assert len(attempts)==2 and marker.read_bytes()==saved
    assert w.phase=='Esperando / error'


# 1.5.2: an observer is never a contender for the project lock.
def test_observer_reads_old_complete_inventory_while_writer_heartbeats(project,monkeypatch):
    src,_,p=project; f=put(src,'old.xml',b'abc');w=new(p);ready(w);f.unlink();w.cycle()
    snap=read_json(w.store.snapshot); snap['time']=time.time()-120;snap['inventory_time']=snap['time']
    eng.atomic_json(w.store.snapshot,snap)
    eng.atomic_json(w.store.activity,{**snap,'host':'writer','client_id':'writer','phase':'Copiando','time':time.time()})
    # Match the inventory's owner/session while keeping the heartbeat much newer.
    snap.update(host='writer',client_id='writer');eng.atomic_json(w.store.snapshot,snap)
    def forbid(*_):pytest.fail('observer must not open the project lock')
    monkeypatch.setattr(io,'project_lock_held',forbid)
    events=[];reader=eng.Engine(p,events.append,client_id='reader')
    with io.project_lock(w.store.meta/'lock'):
        monkeypatch.setattr(io,'project_lock',forbid)
        reader.observe_without_disk();d=events[-1]
        assert d['remote_active'] and d['inventory_read_ok'] and not d['inventory_lagging']
        assert d['source_inventory_complete'] and d['conflicts']==1
        assert d['conflict_rows'][0]['rel']=='old.xml' and d['lock_observation'] is None


def test_slow_marker_does_not_gate_bound_inventory_or_heartbeat(project,monkeypatch):
    src,_,p=project; f=put(src,'old.xml',b'abc');w=new(p);ready(w);f.unlink();w.cycle()
    snap=read_json(w.store.snapshot);snap.update(host='writer',client_id='writer')
    eng.atomic_json(w.store.snapshot,snap)
    eng.atomic_json(w.store.activity,{**snap,'phase':'Copiando','time':time.time()})
    entered=threading.Event();release=threading.Event();original=eng.read_telemetry
    def read(path):
        if path.name=='project.json':entered.set();assert release.wait(10)
        return original(path)
    monkeypatch.setattr(eng,'read_telemetry',read)
    def forbid(*_):pytest.fail('observer must not probe the writer lock')
    monkeypatch.setattr(io,'project_lock_held',forbid)
    events=[];reader=eng.Engine(p,events.append,client_id='reader');reader._running=True
    try:
        until=time.monotonic()+5
        while time.monotonic()<until:
            reader.observe_without_disk()
            if entered.is_set() and events[-1].get('inventory_read_ok') and events[-1].get('remote_active'):break
            time.sleep(.02)
        else:pytest.fail('Slow identity read gated inventory or activity')
        assert events[-1]['conflicts']==1 and not events[-1]['inventory_lagging']
        assert events[-1]['monitor_reads']['marker']['pending']
    finally:release.set()


def test_observer_rejects_inventory_with_wrong_identity(project):
    src,_,p=project;f=put(src,'old.xml',b'abc');w=new(p);ready(w);f.unlink();w.cycle()
    snap=read_json(w.store.snapshot);snap['identity']={**p.identity,'volume_id':'different'}
    eng.atomic_json(w.store.snapshot,snap)
    events=[];reader=eng.Engine(p,events.append);reader.observe_without_disk()
    assert not events[-1]['inventory_read_ok'] and not events[-1]['conflict_rows']


def test_observer_preserves_inventory_during_slow_namespace_and_marker(project,monkeypatch):
    src,_,p=project;f=put(src,'old.xml',b'abc');w=new(p);ready(w);f.unlink();w.cycle()
    events=[];reader=eng.Engine(p,events.append);reader.observe_without_disk()
    original=reader._observe
    def observe(kind,path,read,interval=2.,max_age=10.):
        if kind in ('namespace','marker'):return eng.Observation(error='SMB read pending',pending=True)
        return original(kind,path,read,interval,max_age)
    monkeypatch.setattr(reader,'_observe',observe)
    reader.observe_without_disk();assert events[-1]['inventory_read_ok'] and events[-1]['conflicts']==1
    assert not events[-1]['inventory_lagging']


def test_catalog_transient_descriptor_failure_retries_under_lease(project,monkeypatch):
    import errno
    src,_,p=project;put(src,'a',b'abc');w=new(p);ready(w)
    original=eng.read_json;path=w.store.record_path('a');attempts=[]
    def flaky(name,*args,**kw):
        if name==path and not attempts:attempts.append(name);raise OSError(errno.EINVAL,'invalid descriptor')
        return original(name,*args,**kw)
    monkeypatch.setattr(eng,'read_json',flaky);w.cycle()
    assert attempts and w.last_snapshot['source_inventory_complete'] and w.store.get('a')['sha256']==hashlib.sha256(b'abc').hexdigest()


def test_catalog_missing_after_transient_read_aborts_without_publication(project,monkeypatch):
    import errno
    src,_,p=project;put(src,'a',b'abc');w=new(p);ready(w)
    original=eng.read_json;path=w.store.record_path('a');before=w.store.snapshot.read_bytes();attempts=[]
    def flaky(name,*args,**kw):
        if name==path:
            attempts.append(name)
            if len(attempts)==1:raise OSError(errno.EBADF,'invalid descriptor')
            return None
        return original(name,*args,**kw)
    monkeypatch.setattr(eng,'read_json',flaky);w.cycle()
    assert len(attempts)==2 and w.store.snapshot.read_bytes()==before
    assert (p.destination/'a').read_bytes()==b'abc'


def test_observer_request_monitor_uses_shareable_reads(project,monkeypatch):
    from backup_desk import requests
    src,_,p=project;f=put(src,'a.xml',b'abc');w=new(p);ready(w);f.unlink();w.cycle()
    row=w.last_snapshot['conflict_rows'][0]
    ident=requests.enqueue(p,'decisions',[{**row,'action':'delete'}],row['revision'])
    def forbid(*_):pytest.fail('Observer must not hold stable_reader on inbox entry')
    monkeypatch.setattr(io,'stable_reader',forbid)
    active=requests.monitor(p,[ident])['active']
    assert active[0]['id']==ident and active[0]['stage']=='queued'


def test_manual_conflict_idle_does_not_rescan_every_poll_and_wakes_on_request(project):
    from backup_desk import requests
    src,_,p=project;f=put(src,'a.xml',b'abc');w=new(p);ready(w);f.unlink();w.cycle()
    assert w.phase=='Conflictos pendientes';start=w.last_scan
    worker=threading.Thread(target=w.run,daemon=True);worker.start()
    try:
        until=time.monotonic()+10
        while time.monotonic()<until and not (w.last_scan>start and w.phase=='Conflictos pendientes'):time.sleep(.03)
        assert w.phase=='Conflictos pendientes' and w.last_scan>start
        settled=w.last_scan;time.sleep(3.2);assert w.last_scan==settled
        row=w.last_snapshot['conflict_rows'][0]
        ident=requests.enqueue(p,'decisions',[{**row,'action':'keep'}],row['revision'])
        until=time.monotonic()+12
        while time.monotonic()<until:
            receipt=requests.result_for(p,ident)
            if receipt and receipt.get('stage')=='reconciled' and not requests.pending(w.store):break
            time.sleep(.05)
        else:pytest.fail('Manual conflict idle did not wake on request')
        assert not w.last_snapshot['conflict_rows'] and (p.destination/'a.xml').exists()
    finally:w.stop.set();w.wake_reconciliation.set();w.wake_discovery.set();worker.join(5)
