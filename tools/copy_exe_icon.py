"""Copy the existing PE icon group to an ICO, preserving all resolutions.

pefile is already required by PyInstaller and the distribution audit.
The intermediate ICO is a build resource, not a separately shipped asset.
"""
from pathlib import Path
import struct
import sys


def encode_ico(group, read_image):
    if len(group) < 6:
        raise ValueError('Truncated icon group')
    reserved, kind, count = struct.unpack_from('<HHH', group)
    if reserved or kind != 1 or not count or len(group) < 6 + 14 * count:
        raise ValueError('Invalid icon group')
    directory = bytearray(struct.pack('<HHH', 0, 1, count))
    images = []
    offset = 6 + 16 * count
    for index in range(count):
        width, height, colors, reserved, planes, depth, size, ident = struct.unpack_from('<BBBBHHIH', group, 6 + 14 * index)
        data = read_image(ident)
        if not size or len(data) != size:
            raise ValueError('Invalid icon image size')
        directory.extend(struct.pack('<BBBBHHII', width, height, colors, reserved, planes, depth, size, offset))
        images.append(data)
        offset += size
    return bytes(directory) + b''.join(images)


def extract_ico(exe):
    import pefile
    pe = pefile.PE(str(exe), fast_load=True)
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
        def entries(kind):
            return next(e.directory.entries for e in pe.DIRECTORY_ENTRY_RESOURCE.entries if e.id == kind)
        def resource(entry, lang=None):
            variants = entry.directory.entries
            item = next((e for e in variants if e.id == lang), variants[0])
            d = item.data.struct
            return pe.get_data(d.OffsetToData, d.Size), item.id
        group, lang = resource(entries(14)[0])  # RT_GROUP_ICON
        icons = {e.id: e for e in entries(3)}  # RT_ICON
        return encode_ico(group, lambda ident: resource(icons[ident], lang)[0])
    finally:
        pe.close()


def image_set(ico):
    count = struct.unpack_from('<H', ico, 4)[0]
    result = []
    for i in range(count):
        width, height, colors, reserved, planes, depth, size, offset = struct.unpack_from('<BBBBHHII', ico, 6 + i * 16)
        result.append((width, height, colors, depth, ico[offset:offset+size]))
    return sorted(result)


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--verify':
        if image_set(extract_ico(sys.argv[2])) != image_set(extract_ico(sys.argv[3])):
            raise SystemExit('Launcher icon differs from the core icon')
        print('Launcher and core icon resources verified')
    elif len(sys.argv) == 3:
        Path(sys.argv[2]).write_bytes(extract_ico(sys.argv[1]))
    else:
        raise SystemExit('Usage: copy_exe_icon.py EXE ICO | --verify CORE LAUNCHER')
