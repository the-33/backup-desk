from pathlib import Path
import pytest
from backup_desk.migration import migrate_local, STATE_FILES, MARKER
from backup_desk.config import read_json


def test_migration_copies_all_state_not_binaries(tmp_path):
    old=tmp_path/'RodajeBackup';new=tmp_path/'BackupDesk';old.mkdir();new.mkdir()
    for i,name in enumerate(STATE_FILES): (old/name).write_bytes(str(i).encode())
    (old/'App').mkdir();(old/'App'/'RodajeBackup.exe').write_bytes(b'old exe')
    (old/'app.lock').write_bytes(b'lock')
    (new/'App').mkdir();(new/'App'/'BackupDesk.exe').write_bytes(b'new exe')
    assert migrate_local(old,new)
    assert read_json(new/MARKER)=={'schema':1}
    for name in STATE_FILES: assert (old/name).read_bytes()==(new/name).read_bytes()
    assert not (new/'App'/'RodajeBackup.exe').exists()
    assert not (new/'app.lock').exists()
    (new/'settings.json').write_bytes(b'new settings')
    assert not migrate_local(old,new)
    assert (new/'settings.json').read_bytes()==b'new settings'


def test_migration_refuses_conflicting_state_before_any_copy(tmp_path):
    old=tmp_path/'old';new=tmp_path/'new';old.mkdir();new.mkdir()
    (old/'settings.json').write_bytes(b'old');(old/'client.json').write_bytes(b'client')
    (old/'theme.json').write_bytes(b'old theme');(new/'theme.json').write_bytes(b'new theme')
    with pytest.raises(ValueError,match='duplicada'): migrate_local(old,new)
    assert not (new/'settings.json').exists() and not (new/'client.json').exists()
    assert not (new/MARKER).exists()
    assert (new/'theme.json').read_bytes()==b'new theme'


def test_migration_retries_identical_partial_state(tmp_path):
    old=tmp_path/'old';new=tmp_path/'new';old.mkdir();new.mkdir()
    (old/'settings.json').write_bytes(b'settings');(new/'settings.json').write_bytes(b'settings')
    (old/'client.json').write_bytes(b'client')
    assert migrate_local(old,new)
    assert (new/'client.json').read_bytes()==b'client'


def test_clean_install_without_legacy(tmp_path):
    new=tmp_path/'new';new.mkdir()
    assert not migrate_local(tmp_path/'old',new)
    assert not list(new.iterdir())


def test_corrupt_migration_marker_fails_closed(tmp_path):
    old=tmp_path/'old';new=tmp_path/'new';old.mkdir();new.mkdir()
    (new/MARKER).write_text('{"schema":2}')
    with pytest.raises(ValueError): migrate_local(old,new)


def test_release_names_consistent():
    from backup_desk import updater, __version__
    root=Path(__file__).resolve().parents[1]
    assert __version__=='1.5.3'
    assert updater.ASSET=='BackupDesk-windows-x64.zip'
    assert updater.ASSET in (root/'.github/workflows/windows.yml').read_text()
    assert 'BackupDesk.exe' in (root/'build.ps1').read_text()
    assert 'BackupDesk.exe' in (root/'install-release.ps1').read_text()
    assert 'BackupDesk.exe' in updater.APPLY
    assert 'RodajeBackup.exe' not in updater.APPLY


def test_namespace_lookup_rejects_both_and_linked_candidates(tmp_path):
    from backup_desk.config import metadata_dir, META, LEGACY_META
    root=tmp_path/'backup';root.mkdir()
    assert metadata_dir(root)==root/META
    (root/LEGACY_META).mkdir();assert metadata_dir(root)==root/LEGACY_META
    (root/META).mkdir()
    with pytest.raises(ValueError,match='Dos directorios'):metadata_dir(root)
    (root/META).rmdir();(root/LEGACY_META).rmdir()
    other=tmp_path/'other';other.mkdir()
    try:(root/META).symlink_to(other,target_is_directory=True)
    except (OSError,NotImplementedError):pytest.skip('Symlink unavailable on this system')
    with pytest.raises(OSError,match='Enlace'):metadata_dir(root)
