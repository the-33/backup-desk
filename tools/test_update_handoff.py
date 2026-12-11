"""Windows CI only: exercise the real apply helper on disposable dummy binaries.

No profile, installed App, registry entry, or NAS path is used. The existing
legacy test covers failed prerequisite rollback; this test covers new handoff
and startup arguments. Visual shell integration still needs a real desktop.
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backup_desk.updater import APPLY

SOURCE = r'''
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
class App {
    static void Main(string[] args) {
        var root=AppDomain.CurrentDomain.BaseDirectory;
        File.WriteAllText(Path.Combine(root,"launched.txt"),String.Join("|",args));
        File.WriteAllText(Path.Combine(root,"test-pid.txt"),Process.GetCurrentProcess().Id.ToString());
        Thread.Sleep(8500);
    }
}
'''

def check(show_window):
    with tempfile.TemporaryDirectory(prefix='backupdesk-handoff-ci-') as name:
        root=Path(name); dest=root/'App'; work=root/'update'; stage=work/'App'
        dest.mkdir();stage.mkdir(parents=True)
        (dest/'previous.txt').write_text('previous',encoding='utf-8')
        (stage/'VERSION').write_text('1.4.5',encoding='ascii')
        src=root/'fixture.cs';src.write_text(SOURCE,encoding='utf-8')
        csc=Path(os.environ['SystemRoot'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        subprocess.run([str(csc),'/nologo','/target:winexe',f'/out:{stage/"BackupDesk.exe"}',str(src)],check=True)
        # The old executable supplies the real helper tray icon.
        import shutil
        shutil.copyfile(stage/'BackupDesk.exe',dest/'BackupDesk.exe')
        helper=work/'apply.ps1';helper.write_text(APPLY,encoding='utf-8-sig')
        powershell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        parent=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)'])
        child=None
        try:
            child=subprocess.Popen([str(powershell),'-NoProfile','-STA','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(helper),'-ParentPid',str(parent.pid),'-Root',str(root),'-Work',str(work)]+(['-ShowWindow','-ShowProgress'] if show_window else []),creationflags=0x08000000)
            end=time.monotonic()+15
            while not (work/'handoff.ready').exists() and child.poll() is None and time.monotonic()<end:time.sleep(.1)
            assert (work/'handoff.ready').is_file(), 'Updater did not acknowledge tray handoff'
            assert child.poll() is None and (dest/'previous.txt').is_file(), 'Updater replaced App before parent exit'
            parent.terminate();parent.wait(timeout=10)
            assert child.wait(timeout=40)==0, (root/'update.log').read_text(encoding='utf-8',errors='replace')
            args=(dest/'launched.txt').read_text(encoding='utf-8-sig').split('|')
            assert args==(['--updated'] if show_window else ['--tray','--updated']),args
            assert len(list(root.glob('App-previous-*/previous.txt')))==1
            # Let the disposable child exit before removing its directory.
            time.sleep(4)
        finally:
            if parent.poll() is None:parent.terminate();parent.wait(timeout=10)
            if child is not None and child.poll() is None:child.terminate();child.wait(timeout=10)
            # Never stop any installed process: only our fixture's own PID.
            marker=dest/'test-pid.txt'
            if marker.is_file():
                pid=marker.read_text(encoding='utf-8-sig').strip()
                if pid.isdigit():
                    # Confirm the executable path to avoid PID reuse.
                    subprocess.run([str(powershell),'-NoProfile','-NonInteractive','-Command',
                        '$p=Get-Process -Id '+pid+' -ErrorAction SilentlyContinue; if ($p -and $p.Path -eq $env:BACKUPDESK_TEST_EXE) { Stop-Process -Id $p.Id -Force; $p.WaitForExit(5000) }'],env={**os.environ,'BACKUPDESK_TEST_EXE':str(dest/'BackupDesk.exe')},capture_output=True,timeout=10)

if __name__=='__main__':
    if os.name!='nt' or os.environ.get('GITHUB_ACTIONS')!='true':raise SystemExit('This isolated test is for disposable Windows CI only.')
    check(False);check(True);print('Updater handoff and startup arguments: OK')
