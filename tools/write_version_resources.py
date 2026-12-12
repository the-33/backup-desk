"""Generate matching Windows product metadata for both release executables."""
from pathlib import Path
import re
import sys


def write_resources(directory: Path, version: str):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Invalid application version")
    parts = tuple(map(int, version.split("."))) + (0,)
    if any(n > 65535 for n in parts):
        raise ValueError("Version exceeds Windows resource range")
    directory.mkdir(parents=True, exist_ok=True)
    directory.joinpath("backupdesk-version-info.txt").write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={parts}, prodvers={parts}, mask=0x3f,
                    flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('FileDescription', 'Backup Desk'),
    StringStruct('FileVersion', '{version}.0'),
    StringStruct('InternalName', 'BackupDesk-core'),
    StringStruct('OriginalFilename', 'BackupDesk-core.exe'),
    StringStruct('ProductName', 'Backup Desk'),
    StringStruct('ProductVersion', '{version}.0')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")
    directory.joinpath("BackupDeskAssemblyInfo.cs").write_text(f"""using System.Reflection;
[assembly: AssemblyTitle("Backup Desk")]
[assembly: AssemblyDescription("Backup Desk")]
[assembly: AssemblyProduct("Backup Desk")]
[assembly: AssemblyVersion("{version}.0")]
[assembly: AssemblyFileVersion("{version}.0")]
""", encoding="utf-8")


if __name__ == "__main__":
    write_resources(Path(sys.argv[1]), sys.argv[2])
