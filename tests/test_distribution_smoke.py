import subprocess
from pathlib import Path
import pytest
from backup_desk import distribution_smoke
from tools import smoke_distribution


def test_smoke_exception_is_logged_and_returns_failure(tmp_path, monkeypatch):
    trace = tmp_path / 'trace.log'
    monkeypatch.setenv('BACKUP_DESK_SMOKE_LOG', str(trace))
    def fail(stage):
        stage('test stage')
        raise RuntimeError('test failure')
    monkeypatch.setattr(distribution_smoke, '_check', fail)
    assert distribution_smoke.run() == 1
    assert 'test stage' in trace.read_text()
    assert 'RuntimeError: test failure' in trace.read_text()
    assert 'SMOKE FAIL' in trace.read_text()


def test_smoke_success_requires_completed_check(tmp_path, monkeypatch):
    trace = tmp_path / 'trace.log'
    monkeypatch.setenv('BACKUP_DESK_SMOKE_LOG', str(trace))
    monkeypatch.setattr(distribution_smoke, '_check', lambda stage: 0)
    assert distribution_smoke.run() == 0
    assert 'SMOKE PASS' in trace.read_text().splitlines()


def test_smoke_captures_qt_callback_exception(tmp_path, monkeypatch):
    import sys
    trace = tmp_path / 'trace.log'
    monkeypatch.setenv('BACKUP_DESK_SMOKE_LOG', str(trace))
    def callback(stage):
        sys.excepthook(RuntimeError, RuntimeError('callback failure'), None)
        return 0
    monkeypatch.setattr(distribution_smoke, '_check', callback)
    assert distribution_smoke.run() == 1
    assert 'callback failure' in trace.read_text()


@pytest.mark.parametrize('marker,code,expected', [('SMOKE PASS',0,None),('partial',0,RuntimeError),('SMOKE FAIL',1,subprocess.CalledProcessError)])
def test_runner_requires_exit_zero_and_completion(tmp_path, monkeypatch, capsys, marker, code, expected):
    exe = tmp_path / 'BackupDesk.exe'; exe.touch()
    class Process:
        def __init__(self, args, cwd, env):
            self.args = args
            assert args[-1] == '--distribution-smoke-test'
            assert env['QT_QPA_PLATFORM'] == 'windows'
            Path(env['BACKUP_DESK_SMOKE_LOG']).write_text(marker)
        def wait(self, timeout):
            assert timeout == 60
            return code
    monkeypatch.setattr(smoke_distribution.subprocess, 'Popen', Process)
    if expected:
        with pytest.raises(expected): smoke_distribution.run(exe)
    else:
        smoke_distribution.run(exe)
    assert marker in capsys.readouterr().out


def test_runner_timeout_kills_started_process_and_reports_trace(tmp_path, monkeypatch, capsys):
    exe = tmp_path / 'BackupDesk.exe'; exe.touch()
    calls = []
    class Process:
        pid = 123
        def __init__(self, args, cwd, env):
            self.args = args
            Path(env['BACKUP_DESK_SMOKE_LOG']).write_text('Starting Qt event loop')
            self.killed = False
        def wait(self, timeout):
            if not self.killed:
                raise subprocess.TimeoutExpired(self.args, timeout)
            return 1
        def poll(self):
            return 1 if self.killed else None
        def kill(self):
            self.killed = True
            calls.append('kill')
    monkeypatch.setattr(smoke_distribution.subprocess, 'Popen', Process)
    # Use a fake os namespace rather than mutating os.name for pathlib/pytest.
    from types import SimpleNamespace
    import os
    monkeypatch.setattr(smoke_distribution, 'os', SimpleNamespace(name='nt', environ=os.environ))
    monkeypatch.setattr(smoke_distribution.subprocess, 'run', lambda args, **kw: calls.append(args))
    with pytest.raises(subprocess.TimeoutExpired):
        smoke_distribution.run(exe)
    assert calls == [['taskkill','/PID','123','/T','/F'], 'kill']
    assert 'Starting Qt event loop' in capsys.readouterr().out
