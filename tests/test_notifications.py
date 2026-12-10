from rodaje_backup.notifications import CompletionNotifications, profile_key
from rodaje_backup.config import Profile
from dataclasses import replace


def completed(*entries):
    return {'phase':'Al día','nas_online':True,'files':len(entries),'complete':len(entries),
            'backups':[{'rel':rel,'sha256':sha*64,'verified_at':1} for rel,sha in entries]}


def test_first_completion_and_unchanged_scans(tmp_path):
    store=CompletionNotifications(tmp_path/'notifications.json')
    d=completed(('VIDEO/a.mov','a'))
    assert store.observe('p',d)
    for i in range(10):
        assert not store.observe('p',{**d,'phase':'Escaneando'})
        assert not store.observe('p',{**d,'phase':'Preparado'})
        assert not store.observe('p',{**d,'scan_time':i})
    assert not CompletionNotifications(store.path).observe('p',d)


def test_new_material_and_replaced_content(tmp_path):
    store=CompletionNotifications(tmp_path/'notifications.json')
    assert store.observe('p',completed(('a.mov','a')))
    new=completed(('a.mov','a'),('b.mov','b'))
    assert not store.observe('p',{**new,'complete':1,'phase':'Pendientes / esperando'})
    assert store.observe('p',new)
    assert not store.observe('p',new)
    assert store.observe('p',completed(('a.mov','c'),('b.mov','b')))
    assert store.observe('p',completed(('a.mov','a'),('b.mov','b')))


def test_audit_and_removed_files_are_silent(tmp_path):
    store=CompletionNotifications(tmp_path/'notifications.json')
    d=completed(('a.mov','a'),('b.mov','b'))
    assert store.observe('p',d)
    for record in d['backups']:
        record.update(verified_at=9876,source=[123,999],computer='PC2')
    assert not store.observe('p',d)
    assert not store.observe('p',completed(('a.mov','a')))
    assert not store.observe('p',d)


def test_stale_remote_pending_empty_and_errors_do_not_notify(tmp_path):
    store=CompletionNotifications(tmp_path/'notifications.json')
    d=completed(('a.mov','a'))
    for change in ({'stale':True},{'shared':True},{'remote_active':True},{'nas_online':False},
                   {'phase':'Escaneando'},{'complete':0},{'errors':['error']},{'backups':[]}):
        assert not store.observe('p',{**d,**change})
    assert not store.observe('p',completed())
    assert not store.path.exists()
    assert store.observe('p',d)


def test_profiles_are_independent_and_reassigned_target_resets(tmp_path):
    a=Profile('id','A','v','src','src',str(tmp_path))
    b=replace(a,id='other')
    c=replace(a,destination_base=str(tmp_path/'new'))
    assert profile_key(a)==profile_key(replace(a,name='renamed',automatic=False))
    assert len({profile_key(x) for x in (a,b,c)})==3
    store=CompletionNotifications(tmp_path/'notifications.json')
    for p in (a,b,c):
        assert store.observe(profile_key(p),completed(('a','a')))
        assert not store.observe(profile_key(p),completed(('a','a')))


def test_local_storage_failure_still_deduplicates(tmp_path,monkeypatch):
    store=CompletionNotifications(tmp_path/'notifications.json')
    def fail(*args): raise OSError('disk unavailable')
    monkeypatch.setattr('rodaje_backup.notifications.atomic_json',fail)
    d=completed(('a','a'))
    assert store.observe('p',d)
    assert not store.observe('p',d)
