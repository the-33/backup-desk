import hashlib
import json
from pathlib import Path
import zipfile
import pytest
from tools import audit_distribution as audit
from tools.verify_release import verify


def create_runtime(root):
    p=root/'_internal'; p.mkdir(parents=True)
    for name in audit.VC_NAMES:
        (p/name).write_bytes(name.encode())
    (p/'ucrtbase.dll').write_bytes(b'ucrt')
    (p/'api-ms-win-core-file-l1-1-0.dll').write_bytes(b'api')
    sub=p/'PySide6'; sub.mkdir()
    (sub/'VCRUNTIME140.dll').write_bytes(b'new')
    (sub/'Qt6Core.dll').write_bytes(b'qt')
    return p


def test_runtime_removal_and_versions(tmp_path,monkeypatch):
    p=create_runtime(tmp_path)
    monkeypatch.setattr(audit,'pe_version',lambda path: (14,44,35211,0) if path.parent.name=='PySide6' else (14,42,34438,0))
    result=audit.remove_system_runtimes(tmp_path)
    assert len(result['removed_files'])==8
    assert result['required_files']['vcruntime140.dll']=='14.44.35211.0'
    assert result['required_files']['msvcp140.dll']=='14.42.34438.0'
    assert not list(x for x in p.rglob('*') if audit.runtime_kind(x.name))
    assert (p/'PySide6/Qt6Core.dll').read_bytes()==b'qt'
    assert (tmp_path/'check-runtime.ps1').is_file()
    assert json.loads((tmp_path/'RUNTIME-REQUIREMENTS.json').read_text())==result


def test_runtime_fails_closed_before_deleting(tmp_path,monkeypatch):
    p=create_runtime(tmp_path)
    (p/'msvcp999.dll').touch()
    monkeypatch.setattr(audit,'pe_version',lambda p:(14,44,35211,0))
    with pytest.raises(ValueError,match='Unreviewed'):
        audit.remove_system_runtimes(tmp_path)
    assert (p/'ucrtbase.dll').exists() and (p/'msvcp140.dll').exists()


def fake_wheel(tmp_path,monkeypatch):
    wheel_dir=tmp_path/'wheels';wheel_dir.mkdir()
    wheel=wheel_dir/'pyside6_essentials-test.whl'
    with zipfile.ZipFile(wheel,'w') as z:z.writestr('PySide6/Qt6Core.dll',b'qt')
    monkeypatch.setattr(audit,'WHEELS',{wheel.name:audit.digest(wheel)})
    return wheel_dir,wheel


def test_wheel_match_and_tamper(tmp_path,monkeypatch):
    wheels,wheel=fake_wheel(tmp_path,monkeypatch)
    root=tmp_path/'dist';p=root/'_internal/PySide6/Qt6Core.dll';p.parent.mkdir(parents=True);p.write_bytes(b'qt')
    result=audit.verify_wheels(root,wheels)
    assert result['matched_native_files'][0]['origins'][0]['member']=='PySide6/Qt6Core.dll'
    p.write_bytes(b'changed')
    with pytest.raises(ValueError,match='Unmatched Qt'):
        audit.verify_wheels(root,wheels)
    wheel.write_bytes(b'corrupt')
    with pytest.raises(ValueError,match='checksum mismatch'):
        audit.verify_wheels(root,wheels)


def test_wheel_audit_rejects_remaining_microsoft_runtime(tmp_path,monkeypatch):
    wheels,_=fake_wheel(tmp_path,monkeypatch)
    root=tmp_path/'dist';root.mkdir();(root/'MSVCP140.dll').touch()
    with pytest.raises(ValueError,match='System runtime remains'):
        audit.verify_wheels(root,wheels)


def test_archive_detects_modified_native_file(tmp_path):
    root=tmp_path/'release.zip'
    native='_internal/PySide6/Qt6Core.dll';sha=hashlib.sha256(b'qt').hexdigest()
    runtime={'required_files':{n:'14.44.35211.0' for n in audit.VC_NAMES}}
    wheel={'wheels':[{'filename':n,'sha256':h} for n,h in audit.WHEELS.items()], 'matched_native_files':[{'path':native,'sha256':sha}]}
    manifest={'external_runtime':runtime,'wheel_provenance':wheel,'native_binaries':[{'path':native,'sha256':sha}]+[{'path':n,'sha256':hashlib.sha256(b'fixture').hexdigest()} for n in ('BackupDesk.exe','BackupDesk-core.exe')]}
    def make(content):
        with zipfile.ZipFile(root,'w') as z:
            for f in ('LICENSE','licenses/LGPL-3.0.txt','THIRD_PARTY_NOTICES.md','SOURCE.md','CORRESPONDING_SOURCE.md','LICENSE_COMPLIANCE.md','check-runtime.ps1','ensure-runtime.ps1','install-release.ps1','VERSION','BackupDesk.exe','BackupDesk-core.exe'):z.writestr(f,'fixture')
            for n,data in [('BUILD-DEPENDENCIES.json',manifest),('RUNTIME-REQUIREMENTS.json',runtime),('WHEEL-PROVENANCE.json',wheel)]:z.writestr(n,json.dumps(data))
            z.writestr(native,content)
    make(b'qt'); verify(root)
    make(b'bad')
    with pytest.raises(ValueError,match='inventory/hash'):verify(root)


def test_runtime_preflight_before_install_and_update():
    from backup_desk import updater
    root=Path(__file__).resolve().parents[1]
    script=(root/'install-release.ps1').read_text()
    assert script.index('ensure-runtime.ps1')<script.index('Move-Item')
    setup=(root/'installer/setup.nsi').read_text(encoding='utf-8-sig')
    section=setup.split('Section "Backup Desk"')[1].split('SectionEnd')[0]
    assert section.index('ensure-runtime.ps1')<section.index('install-payload.ps1')
    import inspect
    assert 'check_staged_runtime(stage)' in inspect.getsource(updater.download)
    common=(root/'.github/workflows/windows-build.yml').read_text()
    assert 'upload-artifact' not in common and '--draft' in common and 'tools/verify_release.py' in common
