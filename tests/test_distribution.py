from pathlib import Path
import sys
import types
import pytest
from tools.prune_distribution import candidates, prune
from tools.upstream_notices import is_notice
from tools.release_notices import notice_file


def test_prune_only_optional_files(tmp_path):
    for name in ('Qt6Widgets.dll', 'Qt6Pdf.dll', 'qpdf.dll', 'qwindows.dll', 'opengl32sw.dll', 'qtvirtualkeyboardplugin.dll', 'Qt6Qml.dll'):
        (tmp_path / name).touch()
    assert {p.name for p in candidates(tmp_path)} == {'Qt6Pdf.dll','qpdf.dll','opengl32sw.dll','qtvirtualkeyboardplugin.dll','Qt6Qml.dll'}


def test_prune_refuses_imported_library(tmp_path, monkeypatch):
    (tmp_path/'Qt6Widgets.dll').touch(); (tmp_path/'Qt6Qml.dll').touch()
    class PE:
        def __init__(self,*args,**kwargs): self.DIRECTORY_ENTRY_IMPORT = [types.SimpleNamespace(dll=b'Qt6Qml.dll')]
        def parse_data_directories(self,**kwargs): pass
        def close(self): pass
    monkeypatch.setitem(sys.modules,'pefile',types.SimpleNamespace(PE=PE,DIRECTORY_ENTRY={'IMAGE_DIRECTORY_ENTRY_IMPORT':1,'IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT':2}))
    with pytest.raises(RuntimeError): prune(tmp_path)
    assert (tmp_path/'Qt6Qml.dll').exists()


def test_notice_collection_excludes_python_modules():
    assert notice_file(Path('pkg/licenses/LICENSE.txt'))
    assert not notice_file(Path('pkg/licenses/__init__.py'))
    assert not notice_file(Path('pkg/licenses/__pycache__/x.pyc'))
    assert is_notice('src/3rdparty/lib/qt_attribution.json')
    assert is_notice('src/3rdparty/lib/COPYING')
    assert not is_notice('src/3rdparty/lib/LICENSE.py')


def test_installer_and_updater_use_identical_zip():
    root=Path(__file__).resolve().parents[1]
    from backup_desk.updater import ASSET
    script=(root/'installer/setup.nsi').read_text(encoding='utf-8')
    assert ASSET in script and 'RequestExecutionLevel user' in script
    assert 'ExecWait' in script and 'SetErrorLevel 1' in script
    assert 'install-release.ps1' in (root/'installer/install-payload.ps1').read_text(encoding='utf-8')


def test_wizard_owns_optional_launch():
    root=Path(__file__).resolve().parents[1]
    script=(root/'installer/setup.nsi').read_text(encoding='utf-8-sig')
    payload=(root/'installer/install-payload.ps1').read_text()
    assert '!define MUI_FINISHPAGE_RUN ' in script
    assert '!insertmacro MUI_PAGE_FINISH' in script
    assert '-NoLaunch\n' in payload
    assert '-NoLaunch:$Silent' not in payload
    assert 'Start-Process' not in payload


def test_installer_preflight_and_uninstaller_registration():
    root=Path(__file__).resolve().parents[1]
    script=(root/'installer/setup.nsi').read_text(encoding='utf-8-sig')
    check=(root/'installer/check-running.ps1').read_text()
    assert '!insertmacro CheckRunning' in script.split('Function .onInit',1)[1].split('FunctionEnd',1)[0]
    assert 'MB_RETRYCANCEL' in script
    assert 'Get-Process -Name BackupDesk,RodajeBackup' in check
    assert 'exit 10' in check and 'Stop-Process' not in check
    assert 'WriteUninstaller' in script and 'QuietUninstallString' in script
    assert 'HKCU' in script and 'Function un.onInit' in script


def test_uninstall_targets_installed_app_only():
    root=Path(__file__).resolve().parents[1]
    script=(root/'installer/uninstall-payload.ps1').read_text()
    assert "$app = Join-Path $root 'App'" in script
    assert 'Remove-Item -LiteralPath $app -Recurse -Force' in script
    assert 'Remove-Item -LiteralPath $root' not in script
    assert 'ReparsePoint' in script
    assert 'Stop-Process' not in script
    assert 'settings.json' not in script
    assert 'Remove-ItemProperty' in script


def test_prune_unreachable_openssl_pair(tmp_path,monkeypatch):
    imports={'_ssl.pyd':['libssl-3.dll'],'libssl-3.dll':['libcrypto-3.dll'],
             'libcrypto-3.dll':[], 'libssl-3-x64.dll':['libcrypto-3-x64.dll'],
             'libcrypto-3-x64.dll':[]}
    for name in imports: (tmp_path/name).touch()
    class PE:
        def __init__(self,path,**kwargs): self.DIRECTORY_ENTRY_IMPORT=[types.SimpleNamespace(dll=x.encode()) for x in imports[Path(path).name]]
        def parse_data_directories(self,**kwargs): pass
        def close(self): pass
    monkeypatch.setitem(sys.modules,'pefile',types.SimpleNamespace(PE=PE,DIRECTORY_ENTRY={'IMAGE_DIRECTORY_ENTRY_IMPORT':1,'IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT':2}))
    prune(tmp_path)
    assert {p.name for p in tmp_path.iterdir()}=={'_ssl.pyd','libssl-3.dll','libcrypto-3.dll'}
