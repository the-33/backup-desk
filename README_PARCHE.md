# Backup Desk 1.4.9 — monitorización SMB

Aplicar sobre la versión 1.4.8 publicada, incluidos sus correctivos de tests y ciclo de vida Qt. ZIP con raíz directa del proyecto.

## Cambios

- Lectura de telemetría con CreateFileW/ReadFile/CloseHandle, sin convertir el handle en descriptor CRT. Primero ruta UNC ordinaria; alternativa de ruta extendida y lector convencional existente. Compartición de lectura, escritura y borrado. Se conserva la comprobación de componentes contra reparse points.
- Comprobación de ocupación del bloqueo existente con handle nativo de solo lectura y compartición 7; sin crear, escribir ni borrar el bloqueo. El bloqueo exclusivo de escritura no cambia.
- Lectura compatible también del marcador project.json en el observador. No se altera la comprobación de identidad del escritor.
- Si hay estado remoto histórico y el bloqueo sigue ocupado, mostrar actividad remota sin actualizar, conservando el último inventario válido y sin indicar velocidades o progreso en directo. Una lectura reciente y bloqueo ocupado son necesarios para indicar actividad confirmada.
- Regresiones de telemetría atrasada, fallos de lectura, recuperación, estado terminal y prueba nativa de lectura/sondeo Windows.

## Validación

Suite Linux reconstruida: 178 superadas, 2 omitidas (módulo Qt y prueba nativa Win32). Validación real en Windows y dos clientes SMB pendiente. No se ha modificado la escritura de parciales, checkpoints, SHA-256, publicación no destructiva, ni el protocolo del bloqueo exclusivo. Los errores de E/S del escritor requieren diagnóstico separado; no se consideran resueltos por este parche.

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive -Path "$HOME\Downloads\OperaGX\BackupDesk-1.4.9.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -X faulthandler -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Pytest ha fallado: $LASTEXITCODE" }
```
