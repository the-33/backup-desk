"""Advisory transfer estimates. Never used to authorize backup operations."""
from __future__ import annotations
import math
import time

WRITE_PHASES = {'Copiando', 'Reparando bloques'}
READ_PHASES = {'Verificando temporal NAS', 'Verificando copia existente', 'Verificando NAS'}


def clean_metrics(data):
    out = {}
    if not isinstance(data, dict): return out
    for k in ('write', 'read'):
        v = data.get(k)
        if not isinstance(v, dict): continue
        try:
            rate, last, stamp = (float(v[n]) for n in ('rate', 'last', 'time'))
            if all(math.isfinite(x) and x > 0 for x in (rate, last, stamp)):
                out[k] = {'rate': rate, 'last': last, 'time': stamp}
        except (ValueError, TypeError, KeyError, OverflowError): pass
    return out


class TransferMetrics:
    def __init__(self, initial=None):
        self.rates = clean_metrics(initial)
        self.token = None
        self.previous = None

    def observe(self, token, phase, n, now, start, initial):
        kind = 'write' if phase in WRITE_PHASES else 'read' if phase in READ_PHASES else None
        if token != self.token:
            self.token = token; self.previous = (start, initial)
        if kind is None: return
        t, b = self.previous
        dt, delta = now-t, n-b
        # Accumulate until a useful interval or a small complete phase. Avoid
        # treating an initial position of a resumed transfer as measured bytes.
        if delta <= 0 or dt < .05: return
        self.previous = (now, n)
        speed = delta/dt
        old = self.rates.get(kind, {}).get('rate', speed)
        alpha = min(.6, max(.08, 1-math.exp(-dt/8)))
        self.rates = {**self.rates, kind: {'rate': old+(speed-old)*alpha, 'last': speed, 'time': time.time()}}


def remaining_work(snapshot):
    """Approximate bytes of write/readback work for the known source inventory.

    Existing files and resumed partials may need less writing; conflicts,
    extra source hashing, retries, discovery and stability waits can take longer.
    No estimate is a promise of completion or authorization to skip verification.
    """
    pending = max(0, snapshot.get('bytes', 0)-snapshot.get('verified', 0))
    write = read = pending
    c = snapshot.get('current') or {}
    if snapshot.get('stale') or not c: return write, read
    phase = c.get('phase'); size = max(0, min(pending, c.get('total', 0)))
    n = max(0, min(size, c.get('bytes', 0)))
    if phase == 'Copiando': write -= n
    elif phase in ('Guardando temporal', 'Verificando temporal NAS', 'Publicando copia', 'Registrando verificación'):
        write -= size
        if phase in ('Publicando copia', 'Registrando verificación'): read -= size
        elif phase == 'Verificando temporal NAS': read -= n
    # For an existing destination, verification may still lead to a conflict
    # copy. Keep the conservative full write/read budget until confirmed.
    return max(0, write), max(0, read)


def estimate(snapshot):
    rates = clean_metrics(snapshot.get('rates'))
    w, r = remaining_work(snapshot)
    if not snapshot.get('scan_time') or snapshot.get('inventory_reconciling') or snapshot.get('inventory_lagging'): return None
    if not w and not r: return 0
    if (w and 'write' not in rates) or (r and 'read' not in rates): return None
    return (w/rates['write']['rate'] if w else 0)+(r/rates['read']['rate'] if r else 0)


def inventory_only(snapshot):
    """A complete local inventory establishes absence; a NAS manifest alone doesn't."""
    if not snapshot.get('source_inventory_complete') or snapshot.get('rows_truncated'): return []
    present = {r['rel'].casefold() for r in snapshot.get('rows', [])}
    return [r for r in snapshot.get('backups', []) if r.get('rel') and r['rel'].casefold() not in present]
