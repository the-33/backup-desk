# Backup Desk 1.4.3 — distribución y procedencia

Parche para el repositorio 1.4.2 (commit `f4b3cea`). No se modifica el motor, interfaz, perfiles, checkpoints ni esquema NAS. Aplicar sobre el checkout limpio, no sobre `%LOCALAPPDATA%`.

## Aplicar y validar

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive -Path "$HOME\Downloads\OperaGX\BackupDesk-1.4.3.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git add -A
git diff --cached --stat
git commit -m "build: externalize Windows runtimes and audit release provenance"
git push origin main
gh run watch --exit-status
```

Después de pasar CI:

```powershell
git tag -a v1.4.3 -m "Backup Desk 1.4.3 - Distribution provenance"
git push origin v1.4.3
gh run watch --exit-status
$dest = "$HOME\Downloads\OperaGX\BackupDesk-v1.4.3"
gh release download v1.4.3 --dir $dest
gh release view v1.4.3
.\.venv\Scripts\python.exe tools/verify_release.py "$dest\BackupDesk-windows-x64.zip"
```

Los workflows no suben los binarios como artifacts públicos: main/PR verifican y el tag genera el borrador directamente. El borrador 1.4.2 no se publica.

## Requisito nuevo (ambos equipos, antes de publicar)

Windows 10/11 x64 y Microsoft Visual C++ Redistributable x64 instalado en el sistema. El paquete no redistribuye DLL de Microsoft. Si falta o es antiguo, instalar el runtime oficial desde https://aka.ms/vc14/vc_redist.x64.exe (puede pedir elevación); Backup Desk sigue instalándose por usuario. El instalador comprueba el requisito antes de tocar App. Los actualizadores de 1.4.0–1.4.2 aún no tienen ese preflight, por lo que hay que verificarlo **antes de publicar**.

Extraer el ZIP binario a una carpeta temporal en cada ordenador, sin instalar la aplicación, y ejecutar en PowerShell x64 `powershell -NoProfile -ExecutionPolicy Bypass -File .\check-runtime.ps1` desde la carpeta extraída. El resultado debe ser `Microsoft Visual C++ x64 runtime ready.`. Si falla, actualizar el runtime desde Microsoft y repetir. No instalar manualmente la 1.4.3 en el primer equipo.

## Revisión

- El build verifica los dos wheels oficiales mediante hashes contrastados en PyPI y download.qt.io, y cada binario Qt conservado.
- `RUNTIME-REQUIREMENTS.json` registra los DLL retirados y versiones requeridas, `WHEEL-PROVENANCE.json` registra los binarios oficiales; ambos también se incluyen en el manifiesto.
- El archivo distribuido se audita íntegramente; CI comprueba rechazo de requisito imposible, TLS y el instalador.
- Revisar `docs/distribution/LICENSE_COMPLIANCE.md` y `CORRESPONDING_SOURCE.md`: la correspondencia completa de fuentes/configuración upstream aún requiere evidencia adicional; no publicar automáticamente por haber pasado CI. No se ofrece certificación jurídica.
- No se ha ejecutado PowerShell/NSIS ni el binario Windows en el entorno Linux de preparación; validar en CI.
