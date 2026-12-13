"""Read-only retroactive reconciliation of source inventory and old manifests.

A hash match is evidence for a candidate, not authorization to rename or delete
anything. Execution will independently verify the old target under a lease.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass


def valid_hash(value):
    return isinstance(value,str) and len(value)==64 and all(c in '0123456789abcdef' for c in value)


def record_size(record):
    sig=record.get('source')
    if isinstance(sig,list) and len(sig)==2 and type(sig[0]) is int and sig[0]>=0:
        return sig[0]
    return None


@dataclass(frozen=True)
class MoveCandidate:
    old: tuple[str,...]
    new: tuple[str,...]
    sha256: str
    duplicate: bool

    @property
    def unique(self):
        return len(self.old)==len(self.new)==1

    def as_dict(self):
        return {'old':list(self.old),'new':list(self.new),'sha256':self.sha256,'duplicate':self.duplicate,'unique':self.unique}


def plan_reconciliation(entries, catalog, excluded, digest_for, *, complete, detect_moves=True):
    """Classify existing records, regardless of when a discrepancy appeared.

    digest_for(entry) must hash the current source, or return None for an
    unstable/unreadable file. It is called only for matching-size candidates.
    No absence is inferred from incomplete scans. Unknown content is marked
    pending instead of being called a deletion.
    """
    result={'complete':bool(complete),'moves':[],'unresolved':[],'deleted':[],'modified':[],'unclassified':[]}
    if not complete:
        return result
    present={e.rel.casefold():e for e in entries}
    excluded={p.casefold() for p in excluded}
    missing={k:r for k,r in catalog.items() if k not in present and k not in excluded}
    old_by_size=defaultdict(list)
    for k,r in missing.items():
        if record_size(r) is not None and valid_hash(r.get('sha256')):
            old_by_size[record_size(r)].append((k,r))
        else:
            result['unclassified'].append(r['rel'])
    new_by_hash=defaultdict(list)
    unknown_sizes=set()
    if detect_moves:
        for k,e in present.items():
            candidates=old_by_size.get(e.size)
            if k in catalog and catalog[k]['rel']!=e.rel:
                if candidates: unknown_sizes.add(e.size)
                continue
            if not candidates:
                continue
            # Already backed up at the new path? Also include these: prior
            # releases may have copied duplicates before this reconciliation.
            # Unchanged existing paths can share content without being moved;
            # when they match, the candidate is ambiguous, never authoritative.
            sha=digest_for(e)
            if not valid_hash(sha):
                unknown_sizes.add(e.size)
                result['unresolved'].append({'path':e.rel,'old':[r['rel'] for _,r in candidates]})
            else:
                new_by_hash[(e.size,sha)].append(e)
    old_by_hash=defaultdict(list)
    for size, records in old_by_size.items():
        for k,r in records:
            old_by_hash[(size,r['sha256'])].append((k,r))
    consumed=set()
    for (size,sha), old in old_by_hash.items():
        matches=new_by_hash.get((size,sha),[]) if detect_moves else []
        if matches:
            # If another same-size current file has not been read, the group
            # is still unproven: do not advertise a unique automatic move.
            if size in unknown_sizes:
                result['unresolved'].extend({'path':e.rel,'old':[r['rel'] for _,r in old]} for e in matches)
                continue
            paths=tuple(sorted((r['rel'] for _,r in old),key=str.casefold))
            new_paths=tuple(sorted((e.rel for e in matches),key=str.casefold))
            duplicate=any(catalog.get(e.rel.casefold(),{}).get('sha256')==sha for e in matches)
            result['moves'].append(MoveCandidate(paths,new_paths,sha,duplicate).as_dict())
            consumed.update(k for k,_ in old)
    # Any old same-size record with a not-yet-readable candidate is unresolved,
    # not a deletion. This prevents a future automatic policy racing a move.
    result['deleted']=[r['rel'] for k,r in missing.items() if r['rel'] not in result['unclassified'] and k not in consumed and (not detect_moves or record_size(r) not in unknown_sizes)]
    for k,e in present.items():
        r=catalog.get(k)
        if r and r['rel']!=e.rel:
            # The manifest key is case-insensitive even on a case-sensitive
            # destination. Never create a second path or overwrite this key.
            result['moves'].append({'old':[r['rel']],'new':[e.rel],'sha256':r.get('sha256'),'duplicate':False,'unique':False,'case_only':True,'reason':'Cambio de mayúsculas/minúsculas: revisión necesaria'})
            continue
        if r and (r.get('source')!=e.sig or r.get('conflict')):
            result['modified'].append(e.rel)
    return result
