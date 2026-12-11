# Backup Desk 1.4.4 — CI fix

Corrige CS1504 durante la compilación del lanzador .NET Framework. El archivo fuente está en `installer/RuntimeLauncher.cs`, pero se pasaba a `csc.exe` con una ruta relativa que no se resolvió correctamente. Se usa una ruta absoluta nativa, se valida el archivo antes de PyInstaller y se comprueba la generación del ejecutable.

El ZIP incluye el fuente C# original sin modificaciones para recuperar el archivo si faltaba. No modifica la versión, el motor, los perfiles, el actualizador ni el instalador.

## Aplicación

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive "$HOME\Downloads\OperaGX\BackupDesk-1.4.4-ci-fix.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git add build.ps1 installer/RuntimeLauncher.cs tests/test_runtime_provision.py
git diff --cached --stat
git commit -m "fix(build): resolve absolute Windows launcher source path"
git push origin main
gh run watch --exit-status
```

No crear el tag v1.4.4 hasta que CI termine correctamente. Si ya existe, comprobar su estado antes de modificarlo. No reinstalar ninguna aplicación.

Validación local de Python; compilación C# y pruebas de Windows pendientes de CI.
