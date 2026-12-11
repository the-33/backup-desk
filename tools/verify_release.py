"""Offline consistency checks of the exact archive generated for publication."""
from pathlib import Path
import hashlib
import json
import sys
import zipfile
if __package__:
    from .audit_distribution import runtime_kind, WHEELS, VC_NAMES
else:
    from audit_distribution import runtime_kind, WHEELS, VC_NAMES


def verify(archive):
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError('ZIP corruption')
        names=z.namelist()
        if len(set(n.casefold() for n in names))!=len(names):
            raise ValueError('Duplicate ZIP entry')
        m=json.loads(z.read('BUILD-DEPENDENCIES.json').decode('utf-8-sig'))
        runtime=json.loads(z.read('RUNTIME-REQUIREMENTS.json'))
        wheel=json.loads(z.read('WHEEL-PROVENANCE.json'))
        if runtime!=m['external_runtime'] or wheel!=m['wheel_provenance']:
            raise ValueError('Embedded provenance mismatch')
        actual={n:hashlib.sha256(z.read(n)).hexdigest() for n in names if Path(n).suffix.lower() in ('.dll','.pyd','.exe')}
        declared={x['path']:x['sha256'] for x in m['native_binaries']}
        if actual!=declared: raise ValueError('Native inventory/hash mismatch')
        if any(runtime_kind(Path(n).name) for n in actual): raise ValueError('System runtime bundled')
        if set(runtime['required_files'])!=VC_NAMES: raise ValueError('Missing runtime requirements')
        if {w['filename']:w['sha256'] for w in wheel['wheels']}!=WHEELS: raise ValueError('Unexpected wheel pins')
        qt={n:h for n,h in actual.items() if n.lower().startswith(('_internal/pyside6/','_internal/shiboken6/'))}
        if not qt or qt!={x['path']:x['sha256'] for x in wheel['matched_native_files']}: raise ValueError('Qt provenance mismatch')
        for n in ('LICENSE','licenses/LGPL-3.0.txt','THIRD_PARTY_NOTICES.md','SOURCE.md','CORRESPONDING_SOURCE.md','LICENSE_COMPLIANCE.md','check-runtime.ps1','ensure-runtime.ps1','install-release.ps1','VERSION','BackupDesk.exe','BackupDesk-core.exe'):
            if n not in names: raise ValueError(f'Missing {n}')
        print(f'Archive verified: {len(actual)} native files, {len(qt)} Qt files, no bundled system runtime.')

if __name__=='__main__':
    verify(Path(sys.argv[1]))
