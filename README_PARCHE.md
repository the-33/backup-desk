# Backup Desk 1.4.4 — runtime preference restoration fix

El CI alcanza la prueba de rollback del actualizador antiguo, pero falla al restaurar `updates.json`. La causa probable es la conversión de `$null` a cadena vacía por Windows PowerShell 5.1 al llamar a `System.IO.File.Replace`. El parche utiliza una ruta de respaldo explícita en el mismo volumen, conserva los bytes originales y no reemplaza cambios realizados por el usuario durante la provisión. Si la restauración falla, el script devuelve un error, registra el detalle y conserva los archivos de recuperación del bootstrap.

La prueba de Windows conserva las comprobaciones anteriores y añade comparación byte a byte, respeto de modificaciones del usuario y recuperación de preferencias por defecto si el archivo no existía. No instala ni desinstala componentes del sistema en CI. El fallo exacto de PowerShell queda pendiente de confirmar en Windows; no se ha debilitado la aserción original.

## Aplicación

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive "$HOME\Downloads\OperaGX\BackupDesk-1.4.4-runtime-fix.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git add -A
git diff --cached --stat
git commit -m "fix(updater): restore legacy preferences atomically on Windows"
git push origin main
gh run watch --exit-status
```

No cambia la versión 1.4.4, el motor, la interfaz ni los formatos de respaldo. Aplicar sobre el parche CI fix anterior. No generar el tag hasta que CI termine correctamente. Validación local: 137 passed, 1 skipped (Qt no disponible); Windows esperado: 149 pruebas Python, más las pruebas de integración del workflow. No se ha ejecutado Windows PowerShell en este entorno.
