"""Windows file sharing, volume discovery, and non-overwriting publication."""
from __future__ import annotations
import contextlib
import logging
import os
import stat
import hashlib
import struct
import time
from pathlib import Path
from . import io_diag as diag

LOG=logging.getLogger(__name__)
WINDOWS = os.name == 'nt'
if WINDOWS:
    import ctypes as C
    from ctypes import wintypes as W
    import msvcrt
    K = C.WinDLL('kernel32', use_last_error=True)
    M = C.WinDLL('mpr', use_last_error=True)
    K.CreateFileW.argtypes = [W.LPCWSTR,W.DWORD,W.DWORD,W.LPVOID,W.DWORD,W.DWORD,W.HANDLE]
    K.CreateFileW.restype = W.HANDLE
    K.GetFileAttributesW.argtypes = [W.LPCWSTR]
    K.GetFileAttributesW.restype = W.DWORD
    K.CloseHandle.argtypes = [W.HANDLE]
    K.CloseHandle.restype = W.BOOL
    K.ReadFile.argtypes = [W.HANDLE,W.LPVOID,W.DWORD,C.POINTER(W.DWORD),W.LPVOID]
    K.ReadFile.restype = W.BOOL
    K.GetLogicalDrives.argtypes = []
    K.GetLogicalDrives.restype = W.DWORD
    K.GetDriveTypeW.argtypes = [W.LPCWSTR]
    K.GetDriveTypeW.restype = W.UINT
    K.GetVolumeInformationW.argtypes = [W.LPCWSTR,W.LPWSTR,W.DWORD,C.POINTER(W.DWORD),C.POINTER(W.DWORD),C.POINTER(W.DWORD),W.LPWSTR,W.DWORD]
    K.GetVolumeInformationW.restype = W.BOOL
    K.DeviceIoControl.argtypes = [W.HANDLE,W.DWORD,W.LPVOID,W.DWORD,W.LPVOID,W.DWORD,C.POINTER(W.DWORD),W.LPVOID]
    K.DeviceIoControl.restype = W.BOOL
    K.GetVolumeInformationByHandleW.argtypes = [W.HANDLE,W.LPWSTR,W.DWORD,C.POINTER(W.DWORD),C.POINTER(W.DWORD),C.POINTER(W.DWORD),W.LPWSTR,W.DWORD]
    K.GetVolumeInformationByHandleW.restype = W.BOOL
    K.MoveFileExW.argtypes = [W.LPCWSTR,W.LPCWSTR,W.DWORD]
    K.MoveFileExW.restype = W.BOOL
    M.WNetGetConnectionW.argtypes = [W.LPCWSTR,W.LPWSTR,C.POINTER(W.DWORD)]
    M.WNetGetConnectionW.restype = W.DWORD
    INVALID = C.c_void_p(-1).value

class BusyFile(OSError):
    pass

def long_path(path: Path | str) -> str:
    p = os.path.abspath(os.fspath(path))
    if WINDOWS and not p.startswith('\\\\?\\'):
        return '\\\\?\\UNC\\' + p[2:] if p.startswith('\\\\') else '\\\\?\\' + p
    return p

@contextlib.contextmanager
def close_preserving_error(f,path=None):
    try:
        yield f
    except BaseException:
        try: diag.call("handle.close",str(path if path is not None else getattr(f,"name","?")),f.close)
        except OSError: LOG.warning('Error secundario cerrando descriptor',exc_info=True)
        raise
    else: diag.call("handle.close",str(path if path is not None else getattr(f,"name","?")),f.close)

@contextlib.contextmanager
def win_open(path: Path, access: int, share: int, disposition: int, flags: int, mode: str):
    h = diag.native_call("win.CreateFileW",str(path),K.CreateFileW,lambda h:h!=INVALID,
        (long_path(path),access,share,None,disposition,flags,None),access=access,share=share,disposition=disposition,flags=flags)
    if h == INVALID:
        e = C.get_last_error()
        if e in (32,33):
            raise BusyFile(f'Archivo ocupado (Win32 {e}): {path}')
        raise C.WinError(e)
    try:
        fd = msvcrt.open_osfhandle(h, os.O_BINARY | (os.O_RDONLY if mode == 'rb' else os.O_RDWR))
    except BaseException:
        diag.native_call("win.CloseHandle",str(path),K.CloseHandle,bool,(h,))
        raise
    try:
        f = os.fdopen(fd, mode, buffering=0)
    except BaseException:
        os.close(fd)
        raise
    with close_preserving_error(f,path):
        yield f

@contextlib.contextmanager
def monitor_handle(path: Path):
    """Read-only open, compatible with ordinary SMB clients; no CRT descriptor.

    Never used for write authorization. Share read/write/delete so observation
    cannot deny the writer's atomic telemetry replacement.
    """
    names=dict.fromkeys((os.path.abspath(os.fspath(path)),long_path(path)))
    for name in names:
        h=diag.native_call("win.CreateFileW.monitor",str(path),K.CreateFileW,lambda h:h!=INVALID,
            (name,0x80000000,7,None,3,0x80,None),access=0x80000000,share=7,flags=0x80)
        if h!=INVALID: break
        error=C.get_last_error()
        if error in (32,33): raise BusyFile(f'Archivo ocupado (Win32 {error}): {path}')
    else: raise C.WinError(error)
    try: yield h
    except BaseException:
        if not diag.native_call("win.CloseHandle",str(path),K.CloseHandle,bool,(h,)): LOG.warning('Error secundario cerrando handle de lectura: %s',C.get_last_error())
        raise
    else:
        if not diag.native_call("win.CloseHandle",str(path),K.CloseHandle,bool,(h,)): raise C.WinError(C.get_last_error())


def read_monitor_bytes(path: Path, limit=None):
    """Read the replaceable status file using ReadFile on its native handle."""
    with monitor_handle(path) as h:
        buf=C.create_string_buffer(256*1024); n=W.DWORD(); chunks=[]; total=0
        while True:
            if limit is not None and total>=limit:break
            amount=len(buf) if limit is None else min(len(buf),limit-total)
            if not diag.native_call("win.ReadFile",str(path),K.ReadFile,bool,(h,buf,amount,C.byref(n),None)):
                error=C.get_last_error()
                if error==38: break  # ERROR_HANDLE_EOF
                raise C.WinError(error)
            if not n.value: break
            chunks.append(buf.raw[:n.value]); total+=n.value
        return b''.join(chunks)


@diag.traced("shared.read")
def read_shared_bytes(path: Path, limit=None):
    """Observer-only read; never deny write or atomic replacement on Windows.

    If legacy SMB rejects the native read API, retry through a CRT wrapper of
    an explicitly share-all Win32 handle. Do not retry sharing violations or
    long server calls using a different handle. POSIX reads a committed inode.
    """
    if not WINDOWS:
        with path.open('rb') as f:return f.read() if limit is None else f.read(limit)
    started=time.monotonic()
    try:
        return read_monitor_bytes(path) if limit is None else read_monitor_bytes(path,limit)
    except OSError as ex:
        if isinstance(ex,BusyFile) or time.monotonic()-started>=2 or (ex.errno not in (22,9) and getattr(ex,'winerror',None) not in (1,6,50,87)):
            raise
        with win_open(path,0x80000000,7,3,0x80,'rb') as f:
            return f.read() if limit is None else f.read(limit)


@contextlib.contextmanager
def stable_reader(path: Path):
    """Deny concurrent writes/deletes for lifetime of the Windows handle."""
    if WINDOWS:
        # OPEN_REPARSE_POINT prevents following final component links.
        with win_open(path, 0x80000000, 1, 3, 0x00200000 | 0x08000000, 'rb') as f:
            if is_link(path):
                raise OSError('Punto de reanálisis no permitido')
            yield f
    else:
        import fcntl
        fd = os.open(path, os.O_RDONLY | getattr(os,'O_NOFOLLOW',0))
        with close_preserving_error(os.fdopen(fd,'rb',buffering=0)) as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise BusyFile(str(path)) from e
            yield f

@contextlib.contextmanager
def project_lock(path: Path):
    """Server-enforced exclusive SMB open; persistent lock file is never removed."""
    if WINDOWS:
        with win_open(path, 0xC0000000, 0, 4, 0x80 | 0x80000000 | 0x00200000, 'r+b') as f:
            yield f
    else:
        import fcntl
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os,'O_NOFOLLOW',0), 0o600)
        with close_preserving_error(os.fdopen(fd,'r+b',buffering=0),path) as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise BusyFile(str(path)) from e
            yield f

def project_lock_held(path: Path) -> bool | None:
    """Probe an existing lock without creating, deleting or writing anything.

    True means an incompatible open/lock, not proof of a particular owner.
    None means unavailable or indeterminate.
    """
    try:
        if WINDOWS:
            with monitor_handle(path):
                return False
        else:
            import fcntl
            fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
            with os.fdopen(fd, 'rb', buffering=0) as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return True
                return False
    except BusyFile:
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return None


@contextlib.contextmanager
def partial_writer(path: Path):
    if WINDOWS:
        with win_open(path, 0xC0000000, 0, 4, 0x80 | 0x00200000, 'r+b') as f:
            yield f
    else:
        import fcntl
        fd=os.open(path, os.O_RDWR | os.O_CREAT | getattr(os,'O_NOFOLLOW',0), 0o600)
        with close_preserving_error(os.fdopen(fd,'r+b',buffering=0),path) as f:
            try: fcntl.flock(f,fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as e: raise BusyFile(str(path)) from e
            yield f

def publish_no_replace(part: Path, final: Path):
    if WINDOWS:
        # MOVEFILE_WRITE_THROUGH only; never REPLACE_EXISTING or COPY_ALLOWED.
        if not diag.native_call("win.MoveFileExW",str(final),K.MoveFileExW,bool,(long_path(part),long_path(final),8)):
            raise C.WinError(C.get_last_error())
    else:
        os.link(part, final, follow_symlinks=False)
        part.unlink()

@diag.traced("path.lstat")
def is_link(path: Path) -> bool:
    s = path.lstat()
    return stat.S_ISLNK(s.st_mode) or bool(getattr(s,'st_file_attributes',0) & 0x400)

@diag.traced("path.check_components")
def check_components(path: Path):
    """Check every existing component; never follow junctions/symlinks."""
    for p in reversed((path,*path.parents)):
        try:
            if is_link(p):
                raise OSError(f'Enlace o punto de reanálisis no permitido: {p}')
        except FileNotFoundError:
            continue


@diag.traced("path.attributes")
def telemetry_attributes(path: Path) -> int:
    """Win32 attributes without opening a reparse-point handle (legacy SMB)."""
    # Use the normal UNC spelling first, just as ordinary Windows clients do.
    raw=os.path.abspath(os.fspath(path))
    errors=[]
    for name in dict.fromkeys((raw,long_path(path))):
        attrs=diag.native_call("win.GetFileAttributesW",str(path),K.GetFileAttributesW,lambda a:a!=0xffffffff,(name,))
        if attrs!=0xffffffff: return attrs
        errors.append(C.get_last_error())
    raise C.WinError(errors[0])


@diag.traced("path.check_telemetry_components")
def check_telemetry_components(path: Path):
    """Read-only monitor path check; never relax the writer's path policy.

    Some SMB implementations reject the handle-based lstat but return the
    attributes using GetFileAttributesW. Refuse reparse points in either case.
    Fail closed if neither method can establish the attributes.
    """
    for part in reversed((path,*path.parents)):
        try:
            linked=is_link(part)
        except FileNotFoundError:
            continue
        except OSError as ex:
            if not WINDOWS or (getattr(ex,'winerror',None) not in (1,6,50,87) and ex.errno!=22):
                raise OSError(f'Comprobación de ruta {part}: {ex}') from ex
            try:
                linked=bool(telemetry_attributes(part)&0x400)
            except FileNotFoundError:
                continue
            except OSError as fallback:
                raise OSError(f'Atributos de ruta {part}: {ex}; alternativa Win32: {fallback}') from fallback
        if linked:
            raise OSError(f'Enlace o punto de reanálisis no permitido: {part}')


def hardware_id(root: str) -> str:
    """Best effort physical device serial (some USB bridges don't expose it)."""
    if not WINDOWS: return ''
    h=K.CreateFileW('\\\\.\\'+root[:2],0,3,None,3,0,None)
    if h==INVALID: return ''
    try:
        query=C.create_string_buffer(struct.pack('<III',0,0,0))
        buf=C.create_string_buffer(4096); n=W.DWORD()
        if not K.DeviceIoControl(h,0x002D1400,query,12,buf,len(buf),C.byref(n),None) or n.value<36: return ''
        offset=struct.unpack_from('<I',buf.raw,24)[0]
        if not 36<=offset<n.value: return ''
        serial=buf.raw[offset:n.value].split(b'\0',1)[0].strip().upper()
        if len(serial)<4 or len(set(serial))==1 or serial in (b'UNKNOWN',b'123456789',b'1234567890',b'NONE'): return ''
        return hashlib.sha256(serial).hexdigest()
    finally: K.CloseHandle(h)

def check_source_handle(f, expected):
    if not WINDOWS: return
    serial=W.DWORD(); fs=C.create_unicode_buffer(261)
    if not K.GetVolumeInformationByHandleW(msvcrt.get_osfhandle(f.fileno()),None,0,C.byref(serial),None,None,fs,len(fs)):
        raise C.WinError(C.get_last_error())
    if f'{serial.value:08X}:{fs.value.upper()}'!=expected:
        raise OSError('El archivo abierto pertenece a otro volumen')

def volume_info(root: str) -> dict:
    if not WINDOWS:
        s = os.stat(root)
        return {'id': f'local:{s.st_dev}', 'label': root, 'fs': 'local', 'root': root}
    label, fs = C.create_unicode_buffer(261), C.create_unicode_buffer(261)
    serial, maxlen, flags = W.DWORD(), W.DWORD(), W.DWORD()
    if not K.GetVolumeInformationW(root, label, len(label), C.byref(serial), C.byref(maxlen), C.byref(flags), fs, len(fs)):
        raise C.WinError(C.get_last_error())
    return {'id': f'{serial.value:08X}:{fs.value.upper()}', 'label': label.value or root, 'fs': fs.value, 'root': root, 'hardware_id': hardware_id(root)}

def drives() -> list[dict]:
    if not WINDOWS:
        return [volume_info('/')]
    mask = K.GetLogicalDrives()
    result = []
    for i in range(26):
        root = chr(65+i)+':\\'
        if mask & (1<<i) and K.GetDriveTypeW(root) in (2,3):
            try:
                result.append(volume_info(root))
            except OSError:
                pass
    return result

def unc_path(path: str) -> str:
    """Normalize a storage path; resolve mapped network drives to UNC.

    Local fixed/removable volumes are valid destinations too. Credentials
    and any VPN/routing remain entirely outside the application.
    """
    if not str(path).strip() or not Path(path).is_absolute():
        raise ValueError('Selecciona una ruta de destino absoluta.')
    if not WINDOWS:
        return os.path.abspath(path)
    p = Path(path).absolute()
    if str(p).startswith('\\\\'):
        return str(p)
    drive = p.drive
    kind=K.GetDriveTypeW(drive+'\\') if drive else 0
    if kind in (2,3): return str(p)
    if kind != 4:
        raise ValueError('Selecciona una carpeta de almacenamiento local, extraíble o de red.')
    size = W.DWORD(32768)
    buf = C.create_unicode_buffer(size.value)
    rc = M.WNetGetConnectionW(drive, buf, C.byref(size))
    if rc:
        raise OSError(rc, 'No se pudo resolver la unidad de red; introduce su ruta UNC.')
    return str(Path(buf.value).joinpath(*p.parts[1:]))
