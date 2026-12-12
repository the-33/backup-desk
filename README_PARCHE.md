# Backup Desk 1.4.6 — correcciones de monitorización, estimaciones e interfaz

Parche incremental para main después de la automatización de fuentes de la 1.4.5 (b6c7b0b). No mover tags publicados. Mantiene el actualizador de la 1.4.5 para que esta actualización sirva como prueba de su comportamiento real. No cambia el formato de los checkpoints ni las reglas de escritura exclusiva/no sobrescritura.

## Aplicar y validar

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive "$HOME\Downloads\OperaGX\BackupDesk-1.4.6.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git add -A
git diff --cached --stat
git commit -m "fix: remote telemetry, partial ETA and desktop selection polish"
git push origin main
gh run watch --exit-status
```

Validación local: 162 pruebas correctas, un módulo Qt omitido. No se ha ejecutado Windows ni se dispone de la NAS real. El color inactivo usa un 30 % de acento sobre el fondo alterno/nativo; la apariencia exacta debe verificarse en Windows. El estilo Fusion y el dibujo nativo de la barra se conservan. Se identificaron cambios de telemetría susceptibles de explicar la regresión, pero solo la prueba real puede confirmar la causa.

## Release

```powershell
git tag -a v1.4.6 -m "Backup Desk 1.4.6 - Remote monitoring and desktop polish"
git push origin v1.4.6
gh run watch --exit-status
$dest = "$HOME\Downloads\OperaGX\BackupDesk-v1.4.6"
gh release download v1.4.6 --pattern 'BackupDesk-*' --dir $dest
gh release view v1.4.6
.\.venv\Scripts\python.exe tools/verify_release.py "$dest\BackupDesk-windows-x64.zip"
foreach ($name in @('BackupDesk-Setup-windows-x64.exe','BackupDesk-windows-x64.zip')) {
    $file = Join-Path $dest $name
    $expected = ((Get-Content "$file.sha256" -Raw).Trim() -split '\s+')[0]
    if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $expected) { throw "Hash incorrecto: $name" }
    Write-Host "SHA256 correcto: $name"
}
```

Comprobar ocho assets (seis originales y dos fuentes Qt verificadas por CI), no publicar si CI o auditoría fallan. No se necesita descargar manualmente las fuentes de 441 MiB. Una vez revisado: `gh release edit v1.4.6 --draft=false --prerelease=false --latest`.

## Prueba real del actualizador (desde 1.4.5)

Antes de publicar, dejar la ventana abierta en PC1 y Backup Desk en bandeja en PC2; activar búsqueda e instalación automáticas. No pulsar búsqueda manual. Comprobar la detección en el siguiente sondeo (3 min nominales, con backoff), progreso en ventana del PC1, tooltip de PC2 y progreso al pulsar su icono, cierre ordenado tras el archivo activo y recuperación del modo anterior. El tiempo total depende de descarga y de la finalización segura del archivo activo. Confirmar versión 1.4.6 en ambos, sin reinstalar manualmente. El nombre del proceso en Detalles de Windows puede continuar siendo BackupDesk-core.exe, pero el nombre de producto y descripción deben ser Backup Desk.

## Pruebas de monitorización y UI

- Conectar el SSD solo a PC1, reanudar, verificar que PC2 muestra actividad remota y que se refrescan inventario y porcentajes en los dos. Comprobar velocidades de copia y verificación, restante archivo y restante total (parcial si falta una medición; completo cuando existan ambas). Si no hay transferencia activa, las velocidades históricas deben estar marcadas como últimas.
- Las filas de niveles 1 y 2 deben tener al menos 24 px y las inferiores al menos 20 px. Seleccionar una celda fuera de la columna carpeta y cambiar de foco; comprobar el acento suavizado y que se conserva al actualizar la tabla.
- Si sigue mostrando Esperando disco, copiar en ambos ordenadores las líneas recientes de `backup.log` y comprobar el estado de la telemetría NAS. No pulsar Verificar todo ni borrar metadatos. El mensaje de diagnóstico distingue errores de lectura/publicación y desfase de inventario. Revisar la antigüedad de status.json y activity.json desde ambos equipos y los identificadores de sesión/host, no modificar los archivos.
- La prueba de bloqueo SMB aislada sigue disponible en `tools/smb-lock-check.ps1`; realizarla fuera del respaldo real con las instrucciones de README.md. No se ha certificado desde este entorno la exclusión mutua de la NAS física.
