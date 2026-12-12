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
        # Time-weighted EMA: frequent 4 MiB callbacks must not give tiny
        # intervals the same weight as a multi-second transfer sample.
        alpha = -math.expm1(-dt/8)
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


def estimate_info(snapshot):
    """Return (seconds, missing phase rates). Partial ETA is a known-work estimate."""
    rates = clean_metrics(snapshot.get('rates'))
    w, r = remaining_work(snapshot)
    if not snapshot.get('scan_time') or snapshot.get('inventory_reconciling') or snapshot.get('inventory_lagging'):
        return None, []
    work = [(kind, amount) for kind, amount in (('write', w), ('read', r)) if amount]
    if not work: return 0, []
    missing = [kind for kind, amount in work if kind not in rates]
    known = [(kind, amount) for kind, amount in work if kind in rates]
    if not known: return None, missing
    return sum(amount/rates[kind]['rate'] for kind, amount in known), missing


def estimate(snapshot):
    return estimate_info(snapshot)[0]


def current_eta(snapshot):
    """Use phase-specific moving averages, falling back only without samples."""
    if snapshot.get('remote_progress_delayed'): return None
    c = snapshot.get('current') or {}
    if snapshot.get('stale') or not c: return None
    phase = c.get('phase')
    kind = 'write' if phase in WRITE_PHASES else 'read' if phase in READ_PHASES else None
    speed = clean_metrics(snapshot.get('rates')).get(kind, {}).get('rate', c.get('speed', 0))
    return max(0, c.get('total', 0)-c.get('bytes', 0))/speed if speed > 0 else None


def inventory_only(snapshot):
    """A complete local inventory establishes absence; a NAS manifest alone doesn't."""
    if not snapshot.get('source_inventory_complete') or snapshot.get('rows_truncated'): return []
    present = {r['rel'].casefold() for r in snapshot.get('rows', [])}
    present.update(p.casefold() for p in snapshot.get('excluded_paths', []))
    plan=snapshot.get('reconciliation') or {}
    if plan.get('complete'):
        present.update(p.casefold() for group in plan.get('moves',[]) for p in group['old'])
        present.update(p.casefold() for group in plan.get('unresolved',[]) for p in group['old'])
    return [r for r in snapshot.get('backups', []) if r.get('rel') and r['rel'].casefold() not in present]
