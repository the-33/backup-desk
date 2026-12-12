"""Advisory folder scheduling, independent of presentation and NAS authorization."""
from collections import Counter

ROOT_LABEL = '(raíz)'

def folder_counts(paths):
    """Count immediate siblings, including empty folders. Exclude synthetic root."""
    folders = {str(p).casefold() for p in paths if p and p != ROOT_LABEL}
    counts = Counter(p.rpartition('/')[0] for p in folders)
    return {p: counts[p.rpartition('/')[0]] for p in folders}


def effective_priority(path, priorities, counts):
    key = path.casefold()
    return min(max(0, priorities.get(key, 0)), max(0, counts.get(key, 1)-1))


def queue_order(entries, directories, priorities):
    """Group by every ancestor's (priority, name); alphabetic ties are stable.

    Direct files in a parent precede its child folders. Only ready entries are
    queued; unstable material never holds up lower-priority ready material.
    """
    paths = set(directories)
    for entry in entries:
        parts = entry.rel.split('/')[:-1]
        paths.update('/'.join(parts[:i]) for i in range(1,len(parts)+1))
    counts = folder_counts(paths)
    def key(entry):
        parts = entry.rel.split('/')
        parents = tuple((effective_priority('/'.join(parts[:i+1]), priorities, counts), name.casefold(), name)
                        for i,name in enumerate(parts[:-1]))
        return (parents, parts[-1].casefold(), parts[-1])
    return sorted((e for e in entries if e.state == 'Pendiente'), key=key)
