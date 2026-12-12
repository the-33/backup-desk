"""Run the frozen application with the actual Windows Qt platform plugin."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def run(exe: Path):
    exe = exe.resolve(strict=True)
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'windows'
    env.pop('QT_PLUGIN_PATH', None)
    env.pop('QT_QPA_PLATFORM_PLUGIN_PATH', None)
    with tempfile.TemporaryDirectory(prefix='BackupDesk-smoke-') as tmp:
        trace = Path(tmp) / 'smoke.log'
        launcher_trace = trace.with_suffix('.log.launcher')
        env['BACKUP_DESK_SMOKE_LOG'] = str(trace)
        process = subprocess.Popen([str(exe), '--distribution-smoke-test'], cwd=exe.parent, env=env)
        try:
            code = process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            # Target only the process started by this test and its children.
            # Killing only the CLR launcher leaves the frozen GUI running.
            try:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], timeout=10, check=False)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=10)
                show_logs(launcher_trace, trace)
            raise
        show_logs(launcher_trace, trace)
        if code:
            raise subprocess.CalledProcessError(code, process.args)
        if not trace.exists() or 'SMOKE PASS' not in trace.read_text(encoding='utf-8', errors='replace').splitlines():
            raise RuntimeError('Frozen GUI exited without completing the smoke test')
        print('Frozen GUI self-test passed', flush=True)


def show_logs(*paths):
    for path in paths:
        print(f'--- {path.name} ---', flush=True)
        print(path.read_text(encoding='utf-8-sig', errors='replace') if path.exists() else '(no trace produced)', flush=True)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
