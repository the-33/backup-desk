"""Self-test the frozen GUI without reading/writing user profiles or NAS data."""
def run():
    import hashlib
    import ssl
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QLabel
    from PySide6.QtNetwork import QNetworkAccessManager
    from .ui import apply_theme, icon, SpeedGraph
    app = QApplication(['Backup Desk distribution self-test'])
    assert ssl.OPENSSL_VERSION and hashlib.sha256(b'backup').digest()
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
