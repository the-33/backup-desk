from dataclasses import replace
from pathlib import Path
import hashlib
import pytest
from backup_desk.ignore_rules import IgnoreRules
from backup_desk.policy import Policy, identity_matches, load_policy, save_policy
from backup_desk.reconciliation import plan_reconciliation
from backup_desk.config import atomic_json, read_json
from backup_desk.engine import Entry


def test_backup_rules_last_match_even_inside_git_ignored_directory(tmp_path):
    (tmp_path/'.gitignore').write_text('cache/\n*.xml\n',encoding='utf-8')
    (tmp_path/'cache').mkdir()
    (tmp_path/'cache'/'.gitignore').write_text('!*.xml\n',encoding='utf-8')
    rules=IgnoreRules('*.xml\n!/cache/keep.xml\n',True)
    rules.enter('',tmp_path);rules.enter('cache',tmp_path/'cache')
    assert rules.decide('cache/keep.xml').excluded is False
    assert rules.decide('cache/keep.xml').origin=='.bckignore'
    assert rules.decide('cache/other.xml').excluded
    assert rules.decide('cache/clip.mov').excluded
    assert not IgnoreRules('',False).decide('cache/clip.mov').excluded


def test_nested_git_rules_relative_to_parent(tmp_path):
    (tmp_path/'.gitignore').write_text('*.xml\nfoo/**\n!foo/allow.wav\n',encoding='utf-8')
    (tmp_path/'nested').mkdir();(tmp_path/'foo').mkdir()
    (tmp_path/'nested'/'.gitignore').write_text('!keep.xml\n/local.mov\n',encoding='utf-8')
    rules=IgnoreRules('',True)
    for rel in ('','nested','foo'):rules.enter(rel,tmp_path/rel)
    assert not rules.decide('nested/keep.xml').excluded
    assert rules.decide('nested/other.xml').excluded
    assert rules.decide('nested/local.mov').excluded
    assert not rules.decide('local.mov').excluded
    assert not rules.decide('foo/allow.wav').excluded
    assert rules.decide('foo/other.wav').excluded


def test_backup_rules_slashes_wildcards_and_escaped_comments():
    rules=IgnoreRules('# comment\n\\#file\n*.tmp\n/only/\n**/Cache/\n!/a/Cache/keep.tmp\n')
    for path in ('#file','a/x.tmp','only/file','a/Cache/file'):
        assert rules.decide(path).excluded,path
    for path in ('a/only/file','a/Cache/keep.tmp','a/clip.mov'):
        assert not rules.decide(path).excluded,path


def test_policy_migrates_marker_and_detects_conflicting_edit(tmp_path):
    identity={'schema':1,'volume_id':'v','source_rel':'src','folder_name':'src'}
    marker=tmp_path/'project.json';atomic_json(marker,identity)
    old=load_policy(tmp_path,read_json(marker),identity)
    assert old==Policy()
    policy=replace(old,bckignore='*.xml\n!/keep.xml\n',respect_gitignore=True)
    save_policy(tmp_path,identity,policy,lambda:None,expected=old)
    current=read_json(marker)
    assert current['schema']==2 and current!=identity and identity_matches(identity,current)
    assert load_policy(tmp_path,current,identity)==policy
    assert next(tmp_path.glob('rules/*/.bckignore')).read_text()==policy.bckignore
    with pytest.raises(ValueError,match='cambiado'):save_policy(tmp_path,identity,old,lambda:None,expected=old)
    blob=next(tmp_path.glob('rules/*/.bckignore'));blob.write_text('other')
    with pytest.raises(ValueError,match='contenido'):load_policy(tmp_path,current,identity)


def test_failed_policy_commit_does_not_change_active_policy(tmp_path,monkeypatch):
    from backup_desk import policy as module
    identity={'schema':1,'volume_id':'v','source_rel':'src','folder_name':'src'}
    marker=tmp_path/'project.json';atomic_json(marker,identity)
    def fail(*args,**kwargs):raise OSError('interrupted')
    monkeypatch.setattr(module,'atomic_json',fail)
    with pytest.raises(OSError):save_policy(tmp_path,identity,replace(Policy(),bckignore='*.xml'),lambda:None,expected=Policy())
    assert read_json(marker)==identity


def record(rel,data):return {'rel':rel,'source':[len(data),0],'sha256':hashlib.sha256(data).hexdigest()}
def sha(data):return hashlib.sha256(data).hexdigest()


def test_retroactive_duplicate_and_deleted_classification():
    catalog={'old/a.mov':record('old/a.mov',b'abc'),'new/a.mov':record('new/a.mov',b'abc'),'gone.xml':record('gone.xml',b'x')}
    plan=plan_reconciliation([Entry('new/a.mov',3,0)],catalog,[],lambda _:sha(b'abc'),complete=True)
    assert plan['moves']==[{'old':['old/a.mov'],'new':['new/a.mov'],'sha256':sha(b'abc'),'duplicate':True,'unique':True}]
    assert plan['deleted']==['gone.xml']


def test_ambiguous_and_unknown_content_never_inferred_as_deleted():
    catalog={'a':record('a',b'abc'),'b':record('b',b'abc')}
    entries=[Entry('new',3,0),Entry('new2',3,0)]
    plan=plan_reconciliation(entries,catalog,[],lambda _:sha(b'abc'),complete=True)
    assert not plan['moves'][0]['unique'] and not plan['deleted']
    plan=plan_reconciliation(entries,catalog,[],lambda e:sha(b'abc') if e.rel=='new' else None,complete=True)
    assert not plan['moves'] and not plan['deleted'] and {x['path'] for x in plan['unresolved']}=={'new','new2'}


def test_incomplete_or_excluded_never_reported_as_deletion():
    catalog={'a':record('a',b'a')}
    assert not plan_reconciliation([],catalog,[],lambda _:None,complete=False)['deleted']
    assert not plan_reconciliation([],catalog,['A'],lambda _:None,complete=True)['deleted']
