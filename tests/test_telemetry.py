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
