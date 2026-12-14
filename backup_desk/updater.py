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
POLL_MS=180_000
OFFICIAL_REPO="the-33/backup-desk"

class UpdateThrottled(ValueError):
    def __init__(self,seconds):
        self.seconds=max(180,min(3600,int(seconds)))
        super().__init__('GitHub limitó las consultas; se reintentará más tarde')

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

def official_build():
    return defaults()['repo'].casefold()==OFFICIAL_REPO

def settings():
    base=defaults(); saved=read_json(SETTINGS,{}) or {}
    result={**base,**saved}
    # Official packaged releases never silently inherit a different repository.
    if base['repo'].casefold()==OFFICIAL_REPO: result['repo']=OFFICIAL_REPO
    return result

def configure(repo,enabled):
    if official_build(): repo=OFFICIAL_REPO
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
        if ex.code in (403,429):
            import time
            try:
                seconds=int(ex.headers.get('Retry-After') or 0)
                if ex.headers.get('X-RateLimit-Remaining')=='0': seconds=max(seconds,int(ex.headers.get('X-RateLimit-Reset') or 0)-int(time.time()))
            except (TypeError,ValueError,AttributeError): seconds=0
            raise UpdateThrottled(seconds or 600) from ex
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

def download(release,progress=lambda phase,done,total:None):
    DATA.mkdir(parents=True,exist_ok=True)
    work=Path(tempfile.mkdtemp(prefix='update-',dir=DATA)); archive=work/'package.zip'; stage=work/'App'
    try:
        h=hashlib.sha256(); n=0
        progress('Descargando actualización',0,release['size'])
        with request(release['url']) as r, archive.open('xb') as f:
            while b:=r.read(1024*1024):
                n+=len(b)
                if n>release['size']: raise ValueError('Descarga excede tamaño esperado')
                h.update(b); f.write(b); progress('Descargando actualización',n,release['size'])
        if n!=release['size'] or h.hexdigest()!=release['sha']: raise ValueError('SHA-256 o tamaño incorrecto')
        progress('Verificando y preparando archivos',0,0)
        extract_package(archive,stage,release['tag']); progress('Comprobando requisitos de Windows',0,0); check_staged_runtime(stage); archive.unlink(); return work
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

def progress_percent(phase,done,total):
    # Milestones, not a time estimate: 80% is byte-measured download.
    if total:return max(0,min(80,int(80*done/total)))
    if phase.startswith('Verificando'):return 85
    if phase.startswith('Comprobando'):return 90
    return 92

def launch_update(work,show_window=False,show_progress=False):
    if not installed(): raise ValueError('La actualización automática requiere la instalación local App')
    helper=work/'apply.ps1'; helper.write_text(APPLY,encoding='utf-8-sig')
    # No shell interpolation. Helper waits for the current process to exit before replacing binaries.
    powershell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    return subprocess.Popen([str(powershell),'-NoProfile','-STA','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(helper),'-ParentPid',str(os.getpid()),'-Root',str(DATA),'-Work',str(work)]+(['-ShowWindow'] if show_window else [])+(['-ShowProgress'] if show_progress else []),cwd=str(work),creationflags=0x08000000)

APPLY=r'''param([int]$ParentPid,[string]$Root,[string]$Work,[switch]$ShowWindow,[switch]$ShowProgress)
$ErrorActionPreference='Stop'
$dest=Join-Path $Root 'App'
$stage=Join-Path $Work 'App'
$previous=Join-Path $Root ('App-previous-'+[guid]::NewGuid().ToString('N'))
$log=Join-Path $Root 'update.log'
$form=$null; $tray=$null; $trayIcon=$null; $parentClosed=$false; $failed=$false
try {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    $form=New-Object Windows.Forms.Form
    $form.Text='Actualizando Backup Desk'; $form.Width=420; $form.Height=145
    $form.StartPosition='CenterScreen'; $form.ControlBox=$true; $form.MaximizeBox=$false; $form.MinimizeBox=$false
    $form.FormBorderStyle='FixedDialog'; $form.TopMost=$true; $form.ShowInTaskbar=$true
    $label=New-Object Windows.Forms.Label
    $label.SetBounds(18,15,370,28); $form.Controls.Add($label)
    $bar=New-Object Windows.Forms.ProgressBar
    $bar.SetBounds(18,50,370,22); $bar.Minimum=0; $bar.Maximum=100; $bar.Value=92; $form.Controls.Add($bar)
    $tray=New-Object Windows.Forms.NotifyIcon
    $trayIcon=[Drawing.Icon]::ExtractAssociatedIcon((Join-Path $dest 'BackupDesk.exe'))
    if (-not $trayIcon) { $trayIcon=[Drawing.SystemIcons]::Application }
    $tray.Icon=$trayIcon; $tray.Text='Actualizando Backup Desk - 92%'; $tray.Visible=$true
    $tray.add_MouseClick({ $form.Show(); $form.Activate() })
    $form.add_FormClosing({ param($sender,$eventArgs) if (-not $script:finishing) { $eventArgs.Cancel=$true; $form.Hide() } })
    # Keep the helper hidden during handoff; automatic display starts after the old app exits.
    [Windows.Forms.Application]::DoEvents()
} catch { if ($tray) { $tray.Dispose(); $tray=$null }; if ($form) { $form.Dispose(); $form=$null }; Add-Content -LiteralPath $log -Value "No se pudo crear interfaz de actualizacion: $_" -ErrorAction SilentlyContinue }
function Stage($s,$pct=92) {
    if ($tray) { try { $tray.Text=("Actualizando Backup Desk - $pct%"); } catch {} }
    if ($form) { try { $label.Text="$s ($pct%)"; $bar.Value=$pct; [Windows.Forms.Application]::DoEvents() } catch {} }
}
function Start-App([switch]$Updated) {
    $launchArgs=@(); if (-not $ShowWindow) { $launchArgs+='--tray' }; if ($Updated) { $launchArgs+='--updated' }
    $parameters=@{FilePath=(Join-Path $dest 'BackupDesk.exe');WorkingDirectory=$dest;PassThru=$true}
    if ($launchArgs.Count) { $parameters.ArgumentList=$launchArgs }
    Start-Process @parameters
}
function Log($s) { Add-Content -LiteralPath $log -Value "$(Get-Date -Format o) $s" -ErrorAction SilentlyContinue }
try {
    Stage 'Cerrando la versión anterior…'
    if (-not $tray) { throw 'No se pudo iniciar la interfaz de actualización' }
    [IO.File]::WriteAllText((Join-Path $Work 'handoff.ready'),'ready')
    $parent=Get-Process -Id $ParentPid -ErrorAction SilentlyContinue
    $limit=(Get-Date).AddSeconds(120)
    while ($parent -and -not $parent.HasExited -and (Get-Date) -lt $limit) { Stage 'Cerrando la versión anterior…'; Start-Sleep -Milliseconds 100 }
    if ($parent -and -not $parent.HasExited) { throw 'La aplicacion no ha terminado' }
    # The CLR launcher exits after the Python core; allow it to finish before renaming App.
    $deadline=(Get-Date).AddSeconds(15)
    while ((Get-Process -Name BackupDesk -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) { Stage 'Esperando al lanzador de Windows…'; Start-Sleep -Milliseconds 100 }
    if (Get-Process -Name BackupDesk,RodajeBackup,BackupDesk-core -ErrorAction SilentlyContinue) { throw 'Otra instancia sigue abierta' }
    $parentClosed=$true
    if ($form -and ($ShowProgress -or $ShowWindow)) { $form.Show() }
    Stage 'Instalando la actualización…' 95
    Move-Item -LiteralPath $dest -Destination $previous
    try {
        Move-Item -LiteralPath $stage -Destination $dest
        Stage 'Iniciando Backup Desk…' 98
        $p=Start-App -Updated
        $limit=(Get-Date).AddSeconds(5)
        while (-not $p.HasExited -and (Get-Date) -lt $limit) { Stage 'Iniciando Backup Desk…' 98; Start-Sleep -Milliseconds 100 }
        if ($p.HasExited) { throw "Inicio fallido: $($p.ExitCode)" }
        # A standalone installer may have registered an uninstaller outside App.
        # Do not create a broken uninstall entry on older ZIP-only installations.
        try {
            $key='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\BackupDesk'
            if ((Test-Path $key) -and (Test-Path (Join-Path $Root 'Uninstall.exe'))) {
                $v=(Get-Content -LiteralPath (Join-Path $dest 'VERSION') -Raw).Trim()
                Set-ItemProperty -LiteralPath $key -Name DisplayVersion -Value $v
            }
        } catch { Log "No se pudo actualizar el registro de desinstalacion: $_" }
        # Refresh the installed Start menu shortcut without changing its target
        # or creating one for a portable/test instance. Best effort only.
        try {
            $menu=Join-Path ([Environment]::GetFolderPath('Programs')) 'Backup Desk.lnk'
            if (Test-Path -LiteralPath $menu -PathType Leaf) {
                $shell=New-Object -ComObject WScript.Shell
                $shortcut=$shell.CreateShortcut($menu)
                if ($shortcut.TargetPath -eq (Join-Path $dest 'BackupDesk.exe')) {
                    $shortcut.IconLocation=((Join-Path $dest 'BackupDesk-core.exe') + ',0')
                    $shortcut.Save()
                }
            }
        } catch { Log "No se pudo actualizar el icono del acceso directo: $_" }
        Stage 'Actualización instalada' 100
        Log 'Actualizacion instalada; version anterior conservada'
    } catch {
        if (Get-Process -Name BackupDesk,RodajeBackup,BackupDesk-core -ErrorAction SilentlyContinue) { throw }
        if (Test-Path $dest) { Move-Item -LiteralPath $dest -Destination (Join-Path $Work 'failed-App') }
        Move-Item -LiteralPath $previous -Destination $dest
        Stage 'Restaurando la versión anterior…'
        Start-App | Out-Null
        throw
    }
 } catch {
    $failed=$true; Log "ERROR: $_"
    # If the swap failed before its inner rollback, do not leave the user
    # without a running application. Never rename files under a live process.
    if ($parentClosed -and -not (Get-Process -Name BackupDesk,RodajeBackup,BackupDesk-core -ErrorAction SilentlyContinue)) {
        try {
            if (Test-Path -LiteralPath $previous) {
                if (Test-Path -LiteralPath $dest) { Move-Item -LiteralPath $dest -Destination (Join-Path $Work ('failed-App-'+[guid]::NewGuid().ToString('N'))) }
                Move-Item -LiteralPath $previous -Destination $dest
            }
            if (Test-Path -LiteralPath (Join-Path $dest 'BackupDesk.exe')) { Start-App | Out-Null }
        } catch { Log "ERROR restaurando la aplicación anterior: $_" }
    }
    if ($form -and $form.Visible) { [Windows.Forms.MessageBox]::Show("No se pudo completar la actualización. Consulta update.log.","Backup Desk") | Out-Null }
    elseif ($tray) { $tray.ShowBalloonTip(3000,'Backup Desk','No se pudo completar la actualización. Consulta update.log.',[Windows.Forms.ToolTipIcon]::Error); [Windows.Forms.Application]::DoEvents(); Start-Sleep -Seconds 3 }
} finally { $script:finishing=$true; if ($tray) { $tray.Visible=$false; $tray.Dispose() }; if ($form) { $form.Close(); $form.Dispose() } }
if ($failed) { exit 1 }
'''
