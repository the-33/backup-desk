from dataclasses import replace
from types import SimpleNamespace
import pytest
from backup_desk import platform_io as io
from backup_desk.config import Profile
from backup_desk.priorities import queue_order, folder_counts, effective_priority


def entries(*names):
    return [SimpleNamespace(rel=name,state='Pendiente') for name in names]


def test_ancestor_priority_and_ties():
    rows=entries('MAKING_OF/FOTO/a','MAKING_OF/VIDEO/b','VIDEO/R2/z','VIDEO/R1/a','SONIDO/x','VIDEO/R3/y')
    priorities={'making_of':2,'sonido':1,'making_of/foto':1,'video/r1':1,'video/r2':0,'video/r3':0}
    assert [e.rel for e in queue_order(rows,[],priorities)]==['VIDEO/R2/z','VIDEO/R3/y','VIDEO/R1/a','SONIDO/x','MAKING_OF/VIDEO/b','MAKING_OF/FOTO/a']
    assert [e.rel for e in queue_order(rows,[],{})]==sorted(e.rel for e in rows)


def test_ready_only_and_sibling_counts():
    rows=entries('A/a','B/b','B/C/c');rows[0].state='Esperando estabilidad'
    assert [e.rel for e in queue_order(rows,{'A','B','B/C','Empty'},{'b':2})]==['B/b','B/C/c']
    counts=folder_counts({'A','B','B/C','Empty','(raíz)'})
    assert counts=={'a':3,'b':3,'b/c':1,'empty':3}
    assert effective_priority('B/C',{'b/c':9},counts)==0
    assert effective_priority('B',{'b':9},counts)==2


def test_profile_roundtrip_and_identity(tmp_path):
    # Validation/serialization does not access the destination filesystem.
    # Windows requires an absolute UNC path even for a synthetic profile.
    destination=r'\\test-server\test-share' if io.WINDOWS else str(tmp_path)
    p=Profile('id','name','vol','src','src',destination)
    if io.WINDOWS:
        with pytest.raises(ValueError,match='ruta UNC'):
            replace(p,destination_base=str(tmp_path)).validate()
    assert 'folder_priorities' not in p.to_dict()
    q=replace(p,folder_priorities={'video':1,'video/roll_1':2}).validate()
    assert q.identity==p.identity
    assert Profile.from_dict(q.to_dict())==q
    for invalid in ({'../a':0},{'A':1},{'a':-1},{'a':True}):
        with pytest.raises(ValueError,match='Prioridad de carpeta no válida|Ruta relativa no válida'):
            replace(p,folder_priorities=invalid).validate()
