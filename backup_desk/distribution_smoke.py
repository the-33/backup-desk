"""Self-test the frozen GUI without reading/writing user profiles or NAS data."""
def run():
    import hashlib
    import ssl
    import sys
    import os
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QLabel
    from PySide6.QtNetwork import QNetworkAccessManager, QSslSocket
    from .ui import apply_theme, icon, SpeedGraph
    app = QApplication(['Backup Desk distribution self-test'])
    assert ssl.OPENSSL_VERSION and hashlib.sha256(b'backup').digest()
    assert ssl.create_default_context()
    if sys.platform=='win32':
        assert 'schannel' in QSslSocket.availableBackends()
        assert QSslSocket.setActiveBackend('schannel') or QSslSocket.activeBackend()=='schannel'
        assert QSslSocket.supportsSsl()
    if os.environ.get('BACKUP_DESK_TEST_HTTPS') == '1':
        import urllib.request
        req=urllib.request.Request('https://api.github.com/',headers={'User-Agent':'BackupDesk-distribution-test'})
        with urllib.request.urlopen(req,timeout=20) as response:
            assert response.status == 200 and response.read(64)
    network = QNetworkAccessManager(app)
    assert network is not None
    assert not icon().isNull()
    label = QLabel('Backup Desk'); label.resize(220, 100); label.show()
    graph = SpeedGraph(); graph.resize(260, 120); graph.sample(1000000); graph.show()
    for theme in ('Claro', 'Oscuro'):
        apply_theme(app, theme); app.processEvents()
        assert not label.grab().isNull() and not graph.grab().isNull()
    assert not QImage(16, 16, QImage.Format.Format_ARGB32).isNull()
    QTimer.singleShot(100, app.quit)
    return app.exec()
