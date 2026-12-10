"""Run on two Windows clients before using the production folder."""
import argparse
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rodaje_backup import platform_io as io
from rodaje_backup.config import atomic_json, read_json

p=argparse.ArgumentParser(description='Prueba aislada del bloqueo SMB, sin tocar el material.')
p.add_argument('mode',choices=['hold','try','publish']);p.add_argument('base');p.add_argument('--seconds',type=int,default=60)
a=p.parse_args();base=Path(io.unc_path(a.base));folder=base/'.rodaje-backup-smb-probe';io.check_components(folder);folder.mkdir(exist_ok=True)
lock=folder/'lock';io.check_components(lock)
if a.mode=='publish':
    import uuid
    u=uuid.uuid4().hex;part=folder/(u+'.part');final=folder/(u+'.bin')
    part.write_bytes(b'prueba aislada');io.publish_no_replace(part,final)
    part.write_bytes(b'no reemplazar')
    try:io.publish_no_replace(part,final)
    except OSError:
        assert final.read_bytes()==b'prueba aislada';assert part.read_bytes()==b'no reemplazar'
        print('Publicacion sin sobrescritura: OK')
    else:raise SystemExit('ERROR: el destino se sobrescribio')
    atomic_json(folder/(u+'.json'),{'probe':True});assert read_json(folder/(u+'.json'))=={'probe':True}
    print('Manifiesto: OK. Los archivos de prueba pueden borrarse manualmente.')
else:
    try:
        with io.project_lock(lock):
            print('LIBRE: bloqueo exclusivo adquirido.',flush=True)
            if a.mode=='hold':time.sleep(a.seconds)
    except io.BusyFile:print('OCUPADO: otro equipo tiene el bloqueo exclusivo.')
