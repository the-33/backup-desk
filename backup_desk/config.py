from __future__ import annotations
import json, os, uuid, sys, time
from dataclasses import dataclass, asdict, field
from pathlib import Path, PurePosixPath
from . import platform_io as io
from . import io_diag as diag

APP = 'Backup Desk'
DATA = Path(os.environ.get('LOCALAPPDATA', str(Path.home()/'.local/share'))) / 'BackupDesk'
CONFIG = DATA/'settings.json'
LEGACY_DATA = DATA.with_name('RodajeBackup')
META = '.backup-desk'
LEGACY_META = '.rodaje-backup'
RESERVED_META = frozenset((META, LEGACY_META))

@diag.traced("metadata.namespace")
def metadata_dir(dest: Path) -> Path:
    # Never choose a second lock namespace for an existing backup.
    found = []
    # Common ancestors are validated once per namespace lookup, not cached
    # across lookups. Each candidate is still checked for reparse points.
    io.check_components(dest)
    for name in (META, LEGACY_META):
        path = dest/name
        try:
            if io.is_link(path): raise OSError(f'Enlace o punto de reanálisis no permitido: {path}')
            st = diag.call("path.stat",str(path),path.stat)
        except FileNotFoundError: continue
        import stat
        if not stat.S_ISDIR(st.st_mode): raise ValueError(f'Metadatos no válidos: {path}')
        found.append(path)
    if len(found)>1: raise ValueError('Dos directorios de metadatos: no se iniciará ninguna copia. Revisión manual necesaria.')
    return found[0] if found else dest/META


@diag.traced("json.publish")
def atomic_json(path: Path, data, *, durable=True, before_replace=None):
    tmp = path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    replaced=False; created=False
    try:
        with io.close_preserving_error(diag.call('json.open_temp',str(tmp),tmp.open,'x',encoding='utf-8')) as f:
            created=True
            diag.call('json.write_temp',str(tmp),json.dump,data,f,ensure_ascii=False,separators=(',',':'))
            diag.call("json.flush",str(tmp),f.flush)
            if durable: diag.call("json.fsync",str(tmp),os.fsync,f.fileno())
        for attempt in range(5):
            try:
                if before_replace is not None: before_replace()
                diag.call("json.replace",str(path),os.replace,tmp,path); replaced=True; break
            except PermissionError:
                if attempt==4: raise
                time.sleep(.05*(attempt+1))
    finally:
        if created and not replaced:
            try: diag.call("json.cleanup_temp",str(tmp),tmp.unlink,missing_ok=True)
            except OSError: pass

@diag.traced("json.read")
def read_json(path: Path, default=None):
    try:
        with diag.call('json.open_read',str(path),path.open,encoding='utf-8') as f: return diag.call('json.load',str(path),json.load,f)
    except FileNotFoundError: return default

def local_client_id():
    """Stable per-installation identifier, independent of host name or session."""
    path=DATA/'client.json'
    data=read_json(path)
    if data is None:
        DATA.mkdir(parents=True,exist_ok=True)
        data={'id':uuid.uuid4().hex}
        atomic_json(path,data)
    if not isinstance(data,dict) or not isinstance(data.get('id'),str): raise ValueError('Identidad del cliente inválida')
    return uuid.UUID(data['id']).hex


def safe_relative(s: str) -> PurePosixPath:
    p = PurePosixPath(s)
    if p.is_absolute() or any(x in ('..','.') or ':' in x or '\\' in x for x in p.parts):
        raise ValueError('Ruta relativa no válida')
    return p

@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    volume_id: str
    source_rel: str
    folder_name: str
    destination_base: str
    stability_seconds: int = 30
    automatic: bool = True
    local_root: str = '' # used only by non-Windows test runner
    hardware_id: str = '' # optional stable device serial fingerprint
    transfer_block_mib: int = 0 # automatic (4 MiB), or an explicit local I/O size

    folder_priorities: dict[str, int] = field(default_factory=dict) # local advisory scheduling
    destination_volume_id: str = "" # local-only destination binding; never part of shared identity

    @property
    def destination(self) -> Path:
        return Path(self.destination_base)/(self.folder_name+'_BACKUP')

    @property
    def identity(self) -> dict:
        return {'schema':1,'volume_id':self.volume_id,'source_rel':self.source_rel.casefold(),'folder_name':self.folder_name.casefold()}

    def resolve(self, required_hardware: str = '') -> Path | None:
        hardware=required_hardware or self.hardware_id
        if required_hardware and self.hardware_id and required_hardware!=self.hardware_id:
            raise ValueError('Identidad física del disco incompatible con el respaldo')
        roots = [x['root'] for x in io.drives() if x['id']==self.volume_id and (not hardware or x.get('hardware_id')==hardware)] if io.WINDOWS else [self.local_root]
        if len(roots)>1: raise ValueError('Dos volúmenes con el mismo identificador; desconecta uno de ellos.')
        if not roots or not roots[0]: return None
        p = Path(roots[0]).joinpath(*safe_relative(self.source_rel).parts)
        if not p.is_dir(): return None
        io.check_components(p)
        return p

    def validate(self):
        safe_relative(self.source_rel)
        if not isinstance(self.folder_priorities,dict): raise ValueError('Prioridades no válidas')
        for path,rank in self.folder_priorities.items():
            if not isinstance(path,str) or not path or path != path.casefold() or safe_relative(path).as_posix()!=path or path=='.' or type(rank) is not int or rank<0:
                raise ValueError('Prioridad de carpeta no válida')
        if type(self.transfer_block_mib) is not int or self.transfer_block_mib not in (0,1,4,8,16): raise ValueError('Tamaño de bloque no válido')
        if self.hardware_id and (len(self.hardware_id)!=64 or any(c not in '0123456789abcdef' for c in self.hardware_id)): raise ValueError('Identificador físico inválido')
        if not self.volume_id or not self.name or not self.id: raise ValueError('Perfil incompleto')
        if not self.folder_name or self.folder_name in ('.','..') or any(c in self.folder_name for c in '/\\:<>|?*"') or self.folder_name.endswith((' ','.')):
            raise ValueError('Nombre de carpeta inválido')
        if not 5 <= self.stability_seconds <= 3600: raise ValueError('Espera entre 5 y 3600 segundos')
        if not Path(self.destination_base).is_absolute(): raise ValueError('Destino debe ser absoluto')
        if not isinstance(self.destination_volume_id,str): raise ValueError('Identidad de destino inválida')
        return self

    @staticmethod
    def destination_binding(base):
        if io.WINDOWS and not str(base).startswith('\\\\'):
            return io.volume_info(Path(base).anchor)['id']
        return ''

    def check_destination(self):
        if self.destination_volume_id and self.destination_binding(self.destination_base)!=self.destination_volume_id:
            raise OSError('El volumen de destino no coincide con el registrado. No se escribirá en otro disco.')

    def with_destination(self, dest):
        from dataclasses import replace
        if str(dest)==self.destination_base: return self.validate()
        base=io.unc_path(dest)
        return replace(self,destination_base=base,destination_volume_id=self.destination_binding(base)).validate()

    @classmethod
    def create(cls, source: str, dest: str, name: str='', stability_seconds=30):
        p = Path(source).absolute()
        if not p.is_dir(): raise ValueError('La carpeta de origen no existe')
        io.check_components(p)
        root = p.anchor if io.WINDOWS else str(p.parent)
        if io.WINDOWS and root not in [x['root'] for x in io.drives()]:
            raise ValueError('El origen debe estar en un volumen local o extraíble')
        info=io.volume_info(root)
        rel=p.relative_to(root).as_posix()
        folder=p.name or info['label'].replace(':','').replace('\\','')
        base=io.unc_path(dest)
        return cls(uuid.uuid4().hex,name or folder,info['id'],rel,folder,base,stability_seconds,True,root if not io.WINDOWS else '',info.get('hardware_id',''),destination_volume_id=cls.destination_binding(base)).validate()

    @classmethod
    def from_backup(cls, folder: str):
        dest=Path(io.unc_path(folder))
        io.check_components(dest)
        if not dest.name.upper().endswith('_BACKUP'): raise ValueError('Selecciona la carpeta terminada en _BACKUP')
        meta=metadata_dir(dest)
        marker=meta/'project.json'; io.check_components(marker)
        d=read_json(marker)
        if not isinstance(d,dict) or d.get('schema') not in (1,2): raise ValueError('No se encontró un respaldo inicializado por la aplicación.')
        name=dest.name[:-7]
        p=cls(uuid.uuid4().hex,name,d['volume_id'],d['source_rel'],name,str(dest.parent),destination_volume_id=cls.destination_binding(dest.parent)).validate()
        from .policy import identity_matches
        if not identity_matches(p.identity,d): raise ValueError('La carpeta no coincide con el perfil registrado en la NAS.')
        io.check_components(meta/'disk.json')
        disk=read_json(meta/'disk.json',{})
        if disk: p=cls(**{**asdict(p),'hardware_id':disk['hardware_id']}).validate()
        return p

    def to_dict(self):
        d=asdict(self)
        if not self.transfer_block_mib: d.pop('transfer_block_mib')
        if not self.folder_priorities: d.pop('folder_priorities')
        if not self.destination_volume_id: d.pop('destination_volume_id')
        return d

    @classmethod
    def from_dict(cls,d): return cls(**d).validate()

def load_settings():
    d=read_json(CONFIG,{'profiles':[],'start_in_tray':False})
    return [Profile.from_dict(x) for x in d.get('profiles',[])], bool(d.get('start_in_tray',False))

def save_settings(profiles, start_in_tray=False):
    DATA.mkdir(parents=True,exist_ok=True)
    atomic_json(CONFIG,{'profiles':[p.to_dict() for p in profiles],'start_in_tray':start_in_tray})

def set_autostart(enabled: bool):
    if not io.WINDOWS: raise OSError('Disponible en Windows')
    import winreg, subprocess
    args=[str(Path(sys.executable).with_name('BackupDesk.exe')),'--tray'] if getattr(sys,'frozen',False) else [str(Path(sys.executable).with_name('pythonw.exe')),'-m','backup_desk','--tray']
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Run',0,winreg.KEY_SET_VALUE) as k:
        if enabled:
            # In source mode module may not be importable from startup cwd; use absolute launcher.
            if not getattr(sys,'frozen',False): args=[args[0],str(Path(__file__).resolve().parent.parent/'launch.py'),'--tray']
            winreg.SetValueEx(k,'BackupDesk',0,winreg.REG_SZ,subprocess.list2cmdline(args))
        else:
            try: winreg.DeleteValue(k,'BackupDesk')
            except FileNotFoundError: pass

def autostart_enabled():
    if not io.WINDOWS: return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Run') as k: return bool(winreg.QueryValueEx(k,'BackupDesk')[0])
    except OSError: return False
