"""Remove optional Qt features not used by the Widgets application.

Check the PE import tables before removing anything; fail closed if a retained
binary links against a removed file. Windows smoke tests cover plugin loading.
"""
from pathlib import Path
import sys

OPTIONAL = frozenset(x.lower() for x in (
    'qpdf.dll', 'qtvirtualkeyboardplugin.dll', 'Qt6Pdf.dll',
    'Qt6Qml.dll', 'Qt6QmlMeta.dll', 'Qt6QmlModels.dll',
    'Qt6QmlWorkerScript.dll', 'Qt6Quick.dll', 'Qt6VirtualKeyboard.dll',
    'opengl32sw.dll', 'qopensslbackend.dll',
))


def candidates(root):
    return [p for p in root.rglob('*') if p.is_file() and p.name.lower() in OPTIONAL]


def prune(root):
    import pefile
    targets = set(candidates(root))
    names = {p.name.lower() for p in targets}
    imported = set()
    for p in root.rglob('*'):
        if p in targets or not p.is_file() or p.suffix.lower() not in ('.dll', '.pyd', '.exe'):
            continue
        pe = pefile.PE(str(p), fast_load=True)
        try:
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY[k] for k in ('IMAGE_DIRECTORY_ENTRY_IMPORT', 'IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT')])
            imports = {e.dll.decode('ascii').lower() for k in ('DIRECTORY_ENTRY_IMPORT', 'DIRECTORY_ENTRY_DELAY_IMPORT') for e in getattr(pe, k, [])}
            imported.update(imports)
            if imports & names:
                raise RuntimeError(f'{p} depends on optional libraries: {imports & names}')
        finally:
            pe.close()
    # Qt TLS uses Schannel after removing qopensslbackend. CPython's _ssl
    # and _hashlib are retained, including every OpenSSL DLL they import.
    for p in root.rglob('*'):
        name = p.name.lower()
        if p.is_file() and name.startswith(('libssl-3', 'libcrypto-3')) and name.endswith('.dll') and name not in imported:
            targets.add(p)
    for p in sorted(targets):
        print('Remove optional component:', p.relative_to(root))
        p.unlink()


if __name__ == '__main__':
    prune(Path(sys.argv[1]))
