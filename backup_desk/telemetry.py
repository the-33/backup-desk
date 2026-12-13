"""Bounded, advisory storage I/O. No authorization to write backup data.

A blocked OS request cannot be cancelled portably. Keep at most one request
per channel; never create a second worker to escape a hung one. A blocked
inventory request must not prevent heartbeat observations or local UI.
"""
from __future__ import annotations
from dataclasses import dataclass
import threading
import time
import logging

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Observation:
    value: object = None
    error: str = ''
    completed: float = 0.
    pending: bool = False
    duration: float = 0.


class PollSlot:
    def __init__(self):
        self._guard = threading.Lock()
        self._worker = None
        self._key = None
        self._result = None

    def poll(self, key, read, interval=2., max_age=10.):
        now = time.monotonic()
        with self._guard:
            if self._key != key:
                self._key = key
                self._result = None
            result = self._result
            # Slow/failing storage is polled with a bounded cooldown; healthy
            # channels retain their own cadence. No duplicate OS requests.
            cooldown=interval
            if result is not None and (result.error or result.duration>=2):
                cooldown=max(interval,min(30.,max(interval*2,result.duration)))
            if self._worker is None and (result is None or now-result.completed >= cooldown):
                def run():
                    started = time.monotonic()
                    try:
                        value = read()
                        answer = Observation(value, completed=time.monotonic(),duration=time.monotonic()-started)
                    except Exception as ex:
                        answer = Observation(error=str(ex) or type(ex).__name__, completed=time.monotonic(),duration=time.monotonic()-started)
                    finally:
                        elapsed = time.monotonic()-started
                        if elapsed >= 2:
                            LOG.warning('Consulta almacenamiento %s: %.2f s', key, elapsed)
                    with self._guard:
                        if self._key == key:
                            self._result = answer
                        self._worker = None
                self._worker = threading.Thread(target=run, daemon=True, name='backup-observer')
                self._worker.start()
            pending = self._worker is not None
            if result is None:
                return Observation(pending=pending)
            if now-result.completed > max_age:
                return Observation(error='Última consulta demasiado antigua; E/S pendiente' if pending else 'Última consulta demasiado antigua', completed=result.completed, pending=pending)
            return Observation(result.value,result.error,result.completed,pending,result.duration)


class LatestPublisher:
    """One replaceable pending snapshot, no unbounded queue or overlapping writes.

    Shutdown waits for the current I/O before the owner can release its lock.
    This deliberately does not pretend a kernel request can be cancelled.
    """
    def __init__(self, write):
        self.write = write
        self.cv = threading.Condition()
        self.pending = None
        self.closed = False
        self.thread = threading.Thread(target=self._run,daemon=True,name='backup-inventory')
        self.thread.start()

    def submit(self, snapshot):
        with self.cv:
            if not self.closed:
                self.pending = snapshot
                self.cv.notify()

    def _run(self):
        while True:
            with self.cv:
                self.cv.wait_for(lambda: self.closed or self.pending is not None)
                if self.closed: return
                snapshot,self.pending = self.pending,None
            try: self.write(snapshot)
            except Exception: LOG.exception('Error inesperado publicando inventario')

    def close(self):
        with self.cv:
            self.closed = True
            self.pending = None
            self.cv.notify()
        self.thread.join()
