"""Self-test the frozen GUI without reading/writing user profiles or NAS data."""
import faulthandler
import os
import sys
import traceback
from contextlib import nullcontext


def run():
    """Use a real file because PyInstaller's windowed bootloader has no stderr.

    Catch Python exceptions here, rather than letting a windowed bootloader
    display a modal error dialog on an unattended Windows CI worker.
    """
    path = os.environ.get('BACKUP_DESK_SMOKE_LOG')
    context = open(path, 'w', encoding='utf-8', buffering=1) if path else nullcontext(sys.stderr)
    with context as log:
        def stage(message):
            if log is not None:
                print(message, file=log, flush=True)
        watchdog = bool(path)
        if watchdog:
            faulthandler.enable(file=log)
            faulthandler.dump_traceback_later(40, file=log)
        errors = []
        previous_hook = sys.excepthook
        def report_exception(kind, value, tb):
            errors.append(str(value))
            if log is not None:
                traceback.print_exception(kind, value, tb, file=log)
                log.flush()
        sys.excepthook = report_exception
        try:
            stage('Python smoke test entered')
            code = _check(stage)
            if errors:
                raise RuntimeError('Python exception during Qt callback: ' + errors[0])
            if code:
                raise RuntimeError(f'Qt event loop returned {code}')
            stage('SMOKE PASS')
            return 0
        except BaseException:
            report_exception(*sys.exc_info())
            stage('SMOKE FAIL')
            return 1
        finally:
            sys.excepthook = previous_hook
            if watchdog:
                faulthandler.cancel_dump_traceback_later()
                faulthandler.disable()


def _check(stage):
    stage('Importing Python TLS and Qt modules')
    import hashlib
    import ssl
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QLabel
    from PySide6.QtNetwork import QNetworkAccessManager, QSslSocket
    from .ui import apply_theme, icon, SpeedGraph
    stage('Checking backup exclusion backend')
    from .ignore_rules import IgnoreRules
    rules=IgnoreRules('*.xml\n!/folder/keep.xml\n')
    assert rules.decide('folder/drop.xml').excluded and not rules.decide('folder/keep.xml').excluded
    stage('Creating QApplication')
    app = QApplication(['Backup Desk distribution self-test'])
    stage('Checking Python TLS and hashes')
    assert ssl.OPENSSL_VERSION and hashlib.sha256(b'backup').digest()
    assert ssl.create_default_context()
    stage('Checking Qt TLS backend')
    if sys.platform == 'win32':
        assert 'schannel' in QSslSocket.availableBackends()
        assert QSslSocket.setActiveBackend('schannel') or QSslSocket.activeBackend() == 'schannel'
        assert QSslSocket.supportsSsl()
    if os.environ.get('BACKUP_DESK_TEST_HTTPS') == '1':
        stage('Checking HTTPS against GitHub')
        import urllib.request
        req = urllib.request.Request('https://api.github.com/', headers={'User-Agent':'BackupDesk-distribution-test'})
        with urllib.request.urlopen(req, timeout=20) as response:
            assert response.status == 200 and response.read(64)
    stage('Creating Qt network manager')
    network = QNetworkAccessManager(app)
    assert network is not None
    stage('Loading executable icon')
    assert not icon().isNull()
    stage('Creating test widgets')
    label = QLabel('Backup Desk'); label.resize(220, 100); label.show()
    graph = SpeedGraph(); graph.resize(260, 120); graph.sample(1000000); graph.show()
    for theme in ('Claro', 'Oscuro'):
        stage('Rendering theme: ' + theme)
        apply_theme(app, theme); app.processEvents()
        assert not label.grab().isNull() and not graph.grab().isNull()
    assert not QImage(16, 16, QImage.Format.Format_ARGB32).isNull()
    stage('Starting Qt event loop')
    QTimer.singleShot(100, app.quit)
    code = app.exec()
    stage('Qt event loop exited')
    return code
