# Backup Desk 1.4.10 — almacenamiento independiente y recuperación de E/S

Parche incremental sobre 1.4.9 (incluidos los parches de 1.4.8). No requiere modificar Samba, Tailscale, la Raspberry ni el formato compartido de los respaldos. No contiene archivos reales, credenciales ni binarios.

## Cambios

- Destinos locales fijos/extraíbles, unidades de red mapeadas y rutas UNC. Los nuevos perfiles de destino local registran el identificador de volumen; si cambia la letra, se debe seleccionar su nueva ubicación. El origen sigue identificado como volumen local/extraíble, independiente de su letra. Cada ordenador puede abrir el mismo respaldo físico mediante su propia ruta.
- Canales de lectura de identidad, heartbeat, inventario y bloqueo independientes, con una única consulta pendiente por canal. Las consultas de metadatos bloqueadas no congelan el monitor; se conserva el último estado válido y se indica la incertidumbre. No se convierte una respuesta tardía en prueba de actividad actual.
- Publicación de inventario asíncrona con una sola instantánea pendiente; el heartbeat ya tiene su propio hilo. Ambas publicaciones se drenan antes de liberar voluntariamente el bloqueo. Durante reconciliación se preserva el inventario compartido anterior. Se mantiene la sustitución atómica; únicamente heartbeat/inventario prescinden de fsync por ser telemetría prescindible.
- Cualquier error de E/S durante la copia abandona el ciclo de escritura; se preservan el parcial y el error original, y el siguiente ciclo readquiere el bloqueo y reconcilia los manifiestos antes de retomar. No se reutiliza un bloqueo marcado como perdido. Se registran escrituras, flush/fsync y consultas lentas.
- Los checkpoints SHA-256 de 64 MiB, el hash completo independiente antes de publicación, los manifiestos duraderos, la exclusión mutua y la política de no sobrescritura permanecen. La semántica real de persistencia/locking depende del almacenamiento y de Windows; los sistemas que no respetan estos contratos no son adecuados para concurrencia.

## Aplicar y validar (PowerShell)

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive -Path "$HOME\Downloads\OperaGX\BackupDesk-1.4.10.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -X faulthandler -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Pytest ha fallado: $LASTEXITCODE" }
```

```powershell
git status --short
git diff --check
git add -A
git diff --cached --stat
git commit -m "feat: make storage access independent and recover safely from I/O failures"
git push origin main
gh run watch --exit-status
```

## Validación de aceptación

Antes de etiquetar/publicar, comprobar CI. Tras compilar y auditar la release, actualizar ambos clientes, comprobar la copia y el monitor de manera sostenida, preferentemente con datos sintéticos en un respaldo aislado. Verificar que cambiar de red o perder acceso temporalmente produce estado histórico/reintento y que la recuperación no duplica ni sobrescribe archivos, y que un destino local funciona. No desconectar una unidad o la red durante una transferencia de datos irremplazables para probarlo.

El monitor no puede recibir datos nuevos sin acceso al almacenamiento. Una operación SMB bloqueada en Windows puede tardar hasta el timeout del sistema; el parche no fuerza la cancelación de handles ni libera prematuramente el bloqueo. El cliente no puede garantizar que un servidor defectuoso respete locks, fsync o publicaciones atómicas. Las pruebas automatizadas simulan fallos; no reproducen por sí solas el firmware de la NAS real. La interfaz Qt y los handles Win32 requieren validación en Windows.
