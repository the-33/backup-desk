from __future__ import annotations
import json, os, uuid, sys, time
from dataclasses import dataclass, asdict
from pathlib import Path, PurePosixPath
from . import platform_io as io

APP = 'Rodaje Backup'
DATA = Path(os.environ.get('LOCALAPPDATA', str(Path.home()/'.local/share'))) / 'RodajeBackup'
CONFIG = DATA/'settings.json'

def atomic_json(path: Path, data):
    tmp = path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with tmp.open('x',encoding='utf-8') as f:
            json.dump(data,f,ensure_ascii=False,separators=(',',':'))
            f.flush(); os.fsync(f.fileno())
        for attempt in range(5):
            try:
                os.replace(tmp,path); break
            except PermissionError:
                if attempt==4: raise
                time.sleep(.05*(attempt+1))
    finally:
        try: tmp.unlink(missing_ok=True)
        except OSError: pass

def read_json(path: Path, default=None):
    try:
        with path.open(encoding='utf-8') as f: return json.load(f)
    except FileNotFoundError: return default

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

    @property
    def destination(self) -> Path:
        return Path(self.destination_base)/(self.folder_name+'_BACKUP')

    @property
    def identity(self) -> dict:
        return {'schema':1,'volume_id':self.volume_id,'source_rel':self.source_rel.casefold(),'folder_name':self.folder_name.casefold()}

    def resolve(self) -> Path | None:
        roots = [x['root'] for x in io.drives() if x['id']==self.volume_id] if io.WINDOWS else [self.local_root]
        if len(roots)>1: raise ValueError('Dos volúmenes con el mismo identificador; desconecta uno de ellos.')
        if not roots or not roots[0]: return None
        p = Path(roots[0]).joinpath(*safe_relative(self.source_rel).parts)
        if not p.is_dir(): return None
        io.check_components(p)
        return p

    def validate(self):
        safe_relative(self.source_rel)
        if not self.volume_id or not self.name or not self.id: raise ValueError('Perfil incompleto')
        if not self.folder_name or self.folder_name in ('.','..') or any(c in self.folder_name for c in '/\\:<>|?*"') or self.folder_name.endswith((' ','.')):
            raise ValueError('Nombre de carpeta inválido')
        if not 5 <= self.stability_seconds <= 3600: raise ValueError('Espera entre 5 y 3600 segundos')
        if not Path(self.destination_base).is_absolute(): raise ValueError('Destino debe ser absoluto')
        if io.WINDOWS and not self.destination_base.startswith('\\\\'):
            raise ValueError('El destino debe ser una ruta UNC de red')
        return self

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
        return cls(uuid.uuid4().hex,name or folder,info['id'],rel,folder,io.unc_path(dest),stability_seconds,True,root if not io.WINDOWS else '').validate()

    @classmethod
    def from_backup(cls, folder: str):
        dest=Path(io.unc_path(folder))
        io.check_components(dest)
        if not dest.name.upper().endswith('_BACKUP'): raise ValueError('Selecciona la carpeta terminada en _BACKUP')
        marker=dest/'.rodaje-backup'/'project.json'; io.check_components(marker)
        d=read_json(marker)
        if not isinstance(d,dict) or d.get('schema')!=1: raise ValueError('No se encontró un respaldo inicializado por la aplicación.')
        name=dest.name[:-7]
        p=cls(uuid.uuid4().hex,name,d['volume_id'],d['source_rel'],name,str(dest.parent)).validate()
        if p.identity!=d: raise ValueError('La carpeta no coincide con el perfil registrado en la NAS.')
        return p

    @classmethod
    def from_dict(cls,d): return cls(**d).validate()

def load_settings():
    d=read_json(CONFIG,{'profiles':[],'start_in_tray':False})
    return [Profile.from_dict(x) for x in d.get('profiles',[])], bool(d.get('start_in_tray',False))

def save_settings(profiles, start_in_tray=False):
    DATA.mkdir(parents=True,exist_ok=True)
    atomic_json(CONFIG,{'profiles':[asdict(p) for p in profiles],'start_in_tray':start_in_tray})

def set_autostart(enabled: bool):
    if not io.WINDOWS: raise OSError('Disponible en Windows')
    import winreg, subprocess
    args=[sys.executable,'--tray'] if getattr(sys,'frozen',False) else [str(Path(sys.executable).with_name('pythonw.exe')),'-m','rodaje_backup','--tray']
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Run',0,winreg.KEY_SET_VALUE) as k:
        if enabled:
            # In source mode module may not be importable from startup cwd; use absolute launcher.
            if not getattr(sys,'frozen',False): args=[args[0],str(Path(__file__).resolve().parent.parent/'launch.py'),'--tray']
            winreg.SetValueEx(k,'RodajeBackup',0,winreg.REG_SZ,subprocess.list2cmdline(args))
        else:
            try: winreg.DeleteValue(k,'RodajeBackup')
            except FileNotFoundError: pass

def autostart_enabled():
    if not io.WINDOWS: return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Run') as k: return bool(winreg.QueryValueEx(k,'RodajeBackup')[0])
    except OSError: return False
