from pathlib import Path
import pytest
from tools.release_notices import source_links, notice_file


def test_source_links_use_exact_versions():
    links = source_links('6.12.1', '6.12.2', '3.12.6', '6.22.3')
    assert '/6.12/6.12.1/single/qt-everywhere-src-6.12.1.tar.xz' in links['Qt']
    assert '/PySide6-6.12.2-src/pyside-setup-everywhere-src-6.12.2.tar.xz' in links['PySide6 and Shiboken6']
    assert links['CPython'].endswith('/3.12.6/Python-3.12.6.tgz')
    assert links['PyInstaller'].endswith('/v6.22.3.tar.gz')


def test_source_links_reject_unknown_version():
    with pytest.raises(ValueError):
        source_links('6.12.1.dev0', '6.12.1', '3.12.6', '6.22.3')


def test_license_file_detection():
    assert notice_file(Path('PySide6/Qt/licenses/BSD-3-Clause.txt'))
    assert notice_file(Path('PyInstaller-6.22.3.dist-info/licenses/COPYING.txt'))
    assert notice_file(Path('something/LICENSE.txt'))
    assert not notice_file(Path('something/Qt6Core.dll'))


def test_openssl_runtime_version_gate(tmp_path):
    from tools.release_notices import check_openssl_versions
    (tmp_path/'libcrypto-3.dll').write_bytes(b'OpenSSL 3.0.16 11 Feb 2025\x00')
    assert check_openssl_versions(tmp_path,'3.0.16')[0]['version']=='3.0.16'
    (tmp_path/'libcrypto-3-x64.dll').write_bytes(b'OpenSSL 3.5.9 29 Sep 2026\x00')
    with pytest.raises(RuntimeError,match='Undocumented OpenSSL'):
        check_openssl_versions(tmp_path,'3.0.16')
