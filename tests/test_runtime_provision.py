"""Cross-platform checks of the Windows prerequisite integration (not Windows execution)."""
from pathlib import Path
from types import SimpleNamespace
import pytest
from backup_desk import updater

ROOT=Path(__file__).resolve().parents[1]


def test_provision_is_invoked_before_drain(tmp_path,monkeypatch):
    (tmp_path/'RUNTIME-REQUIREMENTS.json').write_text('{}')
    (tmp_path/'ensure-runtime.ps1').touch()
    (tmp_path/'check-runtime.ps1').touch()
    monkeypatch.setattr(updater,'os',SimpleNamespace(name='nt',environ={'SystemRoot':'C:/Windows'}))
    calls=[]
    monkeypatch.setattr(updater.subprocess,'run',lambda args,**kw: (calls.append((args,kw)) or SimpleNamespace(returncode=0)))
    updater.check_staged_runtime(tmp_path)
    assert calls[0][0][-2:]==[str(tmp_path/'ensure-runtime.ps1'),'-Automatic']
    assert calls[0][1]['timeout']==900


@pytest.mark.parametrize('code,phrase',[(1,'se conserva esta versión'),(3010,'reiniciar Windows')])
def test_failed_provision_rejects_staged_update(tmp_path,monkeypatch,code,phrase):
    (tmp_path/'RUNTIME-REQUIREMENTS.json').write_text('{}')
    (tmp_path/'ensure-runtime.ps1').touch()
    monkeypatch.setattr(updater,'os',SimpleNamespace(name='nt',environ={'SystemRoot':'C:/Windows'}))
    monkeypatch.setattr(updater.subprocess,'run',lambda *a,**kw:SimpleNamespace(returncode=code))
    with pytest.raises(ValueError,match=phrase): updater.check_staged_runtime(tmp_path)


def test_older_payload_uses_read_only_runtime_check(tmp_path,monkeypatch):
    (tmp_path/'RUNTIME-REQUIREMENTS.json').write_text('{}')
    (tmp_path/'check-runtime.ps1').touch()
    monkeypatch.setattr(updater,'os',SimpleNamespace(name='nt',environ={'SystemRoot':'C:/Windows'}))
    calls=[]
    monkeypatch.setattr(updater.subprocess,'run',lambda args,**kw: (calls.append(args) or SimpleNamespace(returncode=0)))
    updater.check_staged_runtime(tmp_path)
    assert calls[0][-1]==str(tmp_path/'check-runtime.ps1')
    assert '-Automatic' not in calls[0]


def test_prerequisite_verifies_signature_before_elevation_and_rechecks():
    script=(ROOT/'installer/ensure-runtime.ps1').read_text()
    assert script.index('Invoke-WebRequest')<script.index('Get-AuthenticodeSignature')<script.index('-Verb RunAs')
    assert "-ne 'Valid'" in script and "-ne 'Microsoft Corporation'" in script
    assert "'/install','/passive','/norestart'" in script
    assert script.index('if ((Test-Prerequisite) -ne 0)')>script.index('-Verb RunAs')
    assert 'AddHours(24)' in script and '3010' in script
    assert 'Move-Item' not in script and 'Stop-Process' not in script


def test_legacy_launcher_independent_of_app_rename():
    launcher=(ROOT/'installer/RuntimeLauncher.cs').read_text()
    build=(ROOT/'build.ps1').read_text()
    assert 'Framework64/v4.0.30319/csc.exe' in build
    assert 'BackupDesk-core.exe' in build and 'BackupDesk-core.exe' in launcher
    assert 'runtime-bootstrap-' in launcher and 'WorkingDirectory=work' in launcher
    assert 'PauseLegacyUpdates(work)' in launcher
    assert 'return 42;' in launcher
    assert 'WaitForExit' in launcher and 'return core.ExitCode' in launcher
    assert 'BackupDesk-core' in updater.APPLY
    assert 'AddSeconds(15)' in updater.APPLY


def test_launcher_compiler_uses_resolved_windows_source_path():
    build = (ROOT / 'build.ps1').read_text()
    assert (ROOT / 'installer' / 'RuntimeLauncher.cs').is_file()
    assert r"$launcherSource = Join-Path $PSScriptRoot 'installer\RuntimeLauncher.cs'" in build
    assert 'Test-Path -LiteralPath $launcherSource -PathType Leaf' in build
    assert '(Resolve-Path -LiteralPath $launcherSource).ProviderPath' in build
    assert build.index('Missing runtime launcher source:') < build.index('-m PyInstaller')
    invocation = next(line for line in build.splitlines() if '& $csc /nologo' in line)
    assert invocation.endswith('"/out:$built" $launcherSource $assemblyResource }')
    assert 'Runtime launcher executable was not generated' in build


def test_legacy_preference_restore_uses_explicit_backup_and_reports_errors():
    script = (ROOT / 'installer/ensure-runtime.ps1').read_text()
    assert '[IO.File]::Replace($tmp,$settings,$backup)' in script
    assert "$backup = $tmp + '.bak'" in script
    assert '[IO.File]::Copy($original,$tmp)' in script
    assert '[IO.File]::Replace($tmp,$settings,$null)' not in script
    assert '$restoreFailed = $true' in script
    assert 'if ($Deferred -and -not $restoreFailed)' in script
    assert '[IO.File]::ReadAllText($settings) -ceq [IO.File]::ReadAllText($paused)' in script
