"""Stable public GitHub releases. Download into private local staging; never touch NAS."""
from __future__ import annotations
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, urllib.request, urllib.error, zipfile
from pathlib import Path, PurePosixPath
from . import __version__
from .config import DATA, atomic_json, read_json

REPO_RE=re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z')
ASSET='BackupDesk-windows-x64.zip'
SETTINGS=DATA/'updates.json'
MAX_SIZE=800*1024*1024

def version(s):
    m=re.fullmatch(r'v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)',s)
    if not m: raise ValueError('Versión estable inválida')
    return tuple(map(int,m.groups()))

def valid_repo(repo):
    if not REPO_RE.fullmatch(repo) or any(x in ('.','..') for x in repo.split('/')): raise ValueError('Usa propietario/repositorio de GitHub')
    return repo

def defaults():
    try: repo=(Path(sys.executable).parent/'release-repository.txt').read_text(encoding='utf-8-sig').strip() if getattr(sys,'frozen',False) else ''
    except OSError: repo=''
    return {'repo':repo,'enabled':bool(repo)}

def settings():
    return {**defaults(),**(read_json(SETTINGS,{}) or {})}

def configure(repo,enabled):
    if repo: valid_repo(repo)
    DATA.mkdir(parents=True,exist_ok=True); atomic_json(SETTINGS,{'repo':repo,'enabled':bool(enabled and repo)})

def request(url):
    return urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'BackupDesk/'+__version__,'Accept':'application/vnd.github+json'}),timeout=30)

def select_release(data,repo,current=__version__):
    valid_repo(repo)
    if data.get('draft') or data.get('prerelease'): return None
    tag=data.get('tag_name','')
    if version(tag)<=version(current): return None
    matches=[a for a in data.get('assets',[]) if a.get('name')==ASSET and a.get('state')=='uploaded']
    if len(matches)!=1: raise ValueError('La release no contiene el paquete Windows esperado')
    a=matches[0]; expected=f'https://github.com/{repo}/releases/download/{tag}/{ASSET}'
    if a.get('browser_download_url','').casefold()!=expected.casefold(): raise ValueError('URL de descarga inesperada')
    sha=a.get('digest') or ''
    if not re.fullmatch('sha256:[a-f0-9]{64}',sha): raise ValueError('La release no ofrece un SHA-256 válido')
    size=a.get('size',0)
    if not isinstance(size,int) or not 0<size<=MAX_SIZE: raise ValueError('Tamaño de descarga inválido')
    return {'tag':tag,'url':expected,'sha':sha[7:],'size':size}

def latest(repo):
    try:
        with request(f'https://api.github.com/repos/{valid_repo(repo)}/releases/latest') as r:
            return select_release(json.load(r),repo)
    except urllib.error.HTTPError as ex:
        if ex.code==404:
            raise ValueError('Repositorio privado, inexistente o sin release pública estable (404)') from ex
        raise

def extract_package(archive,stage,tag):
    stage.mkdir(exist_ok=False)
    seen=set(); total=0
    reserved={'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            p=PurePosixPath(item.filename); name=item.filename
            if not p.parts or p.is_absolute() or any(x in ('.','..') or any(c in '<>:|?*\"' or ord(c)<32 for c in x) or x.endswith(('.', ' ')) or x.split('.')[0].upper() in reserved for x in p.parts) or '\\' in name or (item.external_attr>>16)&0o170000==0o120000: raise ValueError('Ruta insegura en ZIP')
            k=str(p).casefold()
            if k in seen: raise ValueError('Ruta duplicada en ZIP')
            seen.add(k); total+=item.file_size
            if total>2*1024**3: raise ValueError('ZIP demasiado grande')
            target=stage.joinpath(*p.parts)
            if item.is_dir(): target.mkdir(parents=True,exist_ok=True); continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with z.open(item) as src,target.open('xb') as dst: shutil.copyfileobj(src,dst)
    if not (stage/'BackupDesk.exe').is_file() or not (stage/'_internal').is_dir() or version((stage/'VERSION').read_text(encoding='utf-8-sig').strip())!=version(tag): raise ValueError('Paquete incompleto o versión incorrecta')

def download(release):
    DATA.mkdir(parents=True,exist_ok=True)
    work=Path(tempfile.mkdtemp(prefix='update-',dir=DATA)); archive=work/'package.zip'; stage=work/'App'
    try:
        h=hashlib.sha256(); n=0
        with request(release['url']) as r, archive.open('xb') as f:
            while b:=r.read(1024*1024):
                n+=len(b)
                if n>release['size']: raise ValueError('Descarga excede tamaño esperado')
                h.update(b); f.write(b)
        if n!=release['size'] or h.hexdigest()!=release['sha']: raise ValueError('SHA-256 o tamaño incorrecto')
        extract_package(archive,stage,release['tag']); check_staged_runtime(stage); archive.unlink(); return work
    except BaseException:
        shutil.rmtree(work,ignore_errors=True); raise

def check_staged_runtime(stage):
    # Check before asking the current application to drain/exit. Older packages
    # have no runtime manifest and retain their bundled dependencies.
    if os.name != 'nt' or not (stage/'RUNTIME-REQUIREMENTS.json').is_file():
        return
    script=stage/'ensure-runtime.ps1'
    provision=script.is_file()
    # Packages from 1.4.3 had a read-only check, not automatic provisioning.
    if not script.is_file(): script=stage/'check-runtime.ps1'
    if not script.is_file(): raise ValueError('Paquete sin comprobacion de runtime')
    powershell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    result=subprocess.run([str(powershell),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(script)]+(['-Automatic'] if provision else []),capture_output=True,timeout=900,creationflags=0x08000000)
    if result.returncode:
        raise ValueError('Microsoft Visual C++ requiere reiniciar Windows' if result.returncode==3010 else 'No se pudo preparar Microsoft Visual C++ x64; se conserva esta versión. Consulta runtime-install.log y reintenta')

def installed():
    return os.name=='nt' and getattr(sys,'frozen',False) and Path(sys.executable).resolve().parent== (DATA/'App').resolve()

def launch_update(work):
    if not installed(): raise ValueError('La actualización automática requiere la instalación local App')
    helper=work/'apply.ps1'; helper.write_text(APPLY,encoding='utf-8-sig')
    # No shell interpolation. Helper waits for the current process to exit before replacing binaries.
    subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(helper),'-ParentPid',str(os.getpid()),'-Root',str(DATA),'-Work',str(work)],cwd=str(work),creationflags=0x08000000)

APPLY=r'''param([int]$ParentPid,[string]$Root,[string]$Work)
$ErrorActionPreference='Stop'
$dest=Join-Path $Root 'App'
$stage=Join-Path $Work 'App'
$previous=Join-Path $Root ('App-previous-'+[guid]::NewGuid().ToString('N'))
$log=Join-Path $Root 'update.log'
function Log($s) { Add-Content -LiteralPath $log -Value "$(Get-Date -Format o) $s" }
try {
    $parent=Get-Process -Id $ParentPid -ErrorAction SilentlyContinue
    if ($parent -and -not $parent.WaitForExit(120000)) { throw 'La aplicacion no ha terminado' }
    # The CLR launcher exits after the Python core; allow it to finish before renaming App.
    $deadline=(Get-Date).AddSeconds(15)
    while ((Get-Process -Name BackupDesk -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 100 }
    if (Get-Process -Name BackupDesk,RodajeBackup,BackupDesk-core -ErrorAction SilentlyContinue) { throw 'Otra instancia sigue abierta' }
    Move-Item -LiteralPath $dest -Destination $previous
    try {
        Move-Item -LiteralPath $stage -Destination $dest
        $p=Start-Process -FilePath (Join-Path $dest 'BackupDesk.exe') -WorkingDirectory $dest -ArgumentList '--tray' -PassThru
        if ($p.WaitForExit(5000)) { throw "Inicio fallido: $($p.ExitCode)" }
        # A standalone installer may have registered an uninstaller outside App.
        # Do not create a broken uninstall entry on older ZIP-only installations.
        try {
            $key='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\BackupDesk'
            if ((Test-Path $key) -and (Test-Path (Join-Path $Root 'Uninstall.exe'))) {
                $v=(Get-Content -LiteralPath (Join-Path $dest 'VERSION') -Raw).Trim()
                Set-ItemProperty -LiteralPath $key -Name DisplayVersion -Value $v
            }
        } catch { Log "No se pudo actualizar el registro de desinstalacion: $_" }
        Log 'Actualizacion instalada; version anterior conservada'
    } catch {
        if (Get-Process -Name BackupDesk,RodajeBackup,BackupDesk-core -ErrorAction SilentlyContinue) { throw }
        if (Test-Path $dest) { Move-Item -LiteralPath $dest -Destination (Join-Path $Work 'failed-App') }
        Move-Item -LiteralPath $previous -Destination $dest
        Start-Process -FilePath (Join-Path $dest 'BackupDesk.exe') -WorkingDirectory $dest -ArgumentList '--tray'
        throw
    }
} catch { Log "ERROR: $_" }
'''
