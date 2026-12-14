import os
import threading
import time
from backup_desk.config import atomic_json, read_json
from backup_desk.telemetry import PollSlot, LatestPublisher
from backup_desk.platform_io import close_preserving_error
import pytest


def test_telemetry_not_fsynced_but_durable_metadata_still_is(tmp_path,monkeypatch):
    calls=[]; real=os.fsync
    def sync(fd): calls.append(fd); real(fd)
    monkeypatch.setattr(os,'fsync',sync)
    path=tmp_path/'status.json'; atomic_json(path,{'phase':'Copiando'},durable=False)
    assert read_json(path)=={'phase':'Copiando'} and not calls
    atomic_json(tmp_path/'record.json',{'sha256':'example'})
    assert len(calls)==1


def test_close_does_not_mask_primary_error():
    class Handle:
        def close(self): raise OSError('secondary close error')
    with pytest.raises(OSError,match='primary write error'):
        with close_preserving_error(Handle()): raise OSError('primary write error')
    with pytest.raises(OSError,match='secondary close error'):
        with close_preserving_error(Handle()): pass


def test_poll_slot_no_duplicate_requests_and_discards_old_path():
    old_started=threading.Event(); release=threading.Event(); calls=[]; slot=PollSlot()
    def old(): calls.append('old'); old_started.set(); assert release.wait(3); return 'old'
    def new(): calls.append('new'); return 'new'
    try:
        slot.poll('old',old,0)
        assert old_started.wait(2)
        for _ in range(20): assert slot.poll('new',new,0).value is None
        assert calls==['old']
        release.set(); deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            result=slot.poll('new',new,10)
            if result.value is not None: break
            time.sleep(.01)
        else: pytest.fail('New query did not start')
        assert result.value=='new' and calls==['old','new']
    finally: release.set()


def test_latest_publisher_coalesces_unbounded_updates():
    entered=threading.Event(); release=threading.Event(); written=[]
    def write(value):
        written.append(value)
        if value==0: entered.set(); assert release.wait(3)
    pub=LatestPublisher(write)
    try:
        pub.submit(0);assert entered.wait(2)
        for i in range(1,100): pub.submit(i)
        release.set(); deadline=time.monotonic()+3
        while time.monotonic()<deadline and written!=[0,99]: time.sleep(.01)
        assert written==[0,99]
    finally: release.set(); pub.close()


def test_cancelled_telemetry_replacement_keeps_previous_file(tmp_path):
    path=tmp_path/'activity.json'; atomic_json(path,{'session':'old'})
    def cancel(): raise OSError('lease lost')
    with pytest.raises(OSError,match='lease lost'):
        atomic_json(path,{'session':'invalid'},durable=False,before_replace=cancel)
    assert read_json(path)=={'session':'old'}
    assert list(tmp_path.iterdir())==[path]


def test_destination_requires_explicit_absolute_path():
    from backup_desk.platform_io import unc_path
    for path in ('','relative/folder'):
        with pytest.raises(ValueError,match='absoluta'): unc_path(path)


def wait_observation(slot, key, read, timeout=3):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        obs=slot.poll(key,read,100)
        if obs.completed: return obs
        time.sleep(.005)
    pytest.fail('Observation did not complete')


def test_shared_read_budget_limits_workers_without_blocking_ui(tmp_path):
    from backup_desk.telemetry import read_budget
    budget=read_budget(tmp_path/'backup')
    assert read_budget(tmp_path/'backup') is budget
    slots=[PollSlot(budget) for _ in range(5)]
    other=PollSlot(read_budget(tmp_path/'other'))
    release=threading.Event(); started=[threading.Event() for _ in range(2)]
    def blocking(i):
        started[i].set(); assert release.wait(5); return i
    calls=[]
    def third(): calls.append(2); return 2
    try:
        for i in range(2): slots[i].poll(i,lambda i=i:blocking(i),100)
        assert all(e.wait(2) for e in started)
        for _ in range(30):
            for i in range(2,5):
                assert slots[i].poll(i,third,100).pending
                assert slots[i]._worker is None
        assert not calls
        assert wait_observation(other,'independent',lambda: 'ok').value=='ok'
        release.set()
        for i in range(2): assert wait_observation(slots[i],i,lambda:None).value==i
        assert wait_observation(slots[2],2,third).value==2
        assert calls==[2]
    finally: release.set()


def test_slow_success_retries_before_old_thirty_second_cooldown(monkeypatch):
    from backup_desk import telemetry
    slot=PollSlot()
    slot._key='read'
    now=100.
    slot._result=telemetry.Observation('old',completed=now-9,duration=65.)
    monkeypatch.setattr(telemetry.time,'monotonic',lambda:now)
    called=threading.Event()
    def read(): called.set();return 'fresh'
    obs=slot.poll('read',read,2,10)
    assert obs.pending and obs.value=='old'
    assert called.wait(2)


def test_slot_discards_result_after_aba_key_change():
    slot=PollSlot();entered=threading.Event();release=threading.Event()
    def old():entered.set();assert release.wait(3);return 'old'
    try:
        slot.poll('A',old,100);assert entered.wait(2)
        slot.poll('B',lambda:None,100);slot.poll('A',lambda:None,100)
        release.set()
        assert wait_observation(slot,'A',lambda:'new').value=='new'
    finally:release.set()
