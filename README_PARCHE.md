# Backup Desk 1.4.5 — Monitorización, estadísticas y actualizaciones

Parche incremental sobre 1.4.4 publicada (incluidos los dos fixes de CI y runtime). No contiene datos de proyectos ni ejecutables. Los perfiles, los manifiestos SHA-256, los checkpoints y el formato de bloqueo siguen siendo compatibles. No se toca el instalador ni el sistema de provisión de Visual C++.

## Cambios

- Actualizaciones automáticas cada 3 minutos y al arrancar, con espera ante límites de GitHub. Canal oficial fijo en la distribución oficial; botón independiente para buscar y opciones de activación. En builds personalizados el repositorio queda en opciones avanzadas.
- Descarga silenciosa si la ventana principal está oculta. Tooltip y menú de bandeja muestran avance; un clic abre solo el diálogo de progreso. Si la ventana principal está visible al comenzar, se abre el diálogo. Progreso por etapas: 0–80 % descarga medida por bytes, 85 % extracción, 90 % requisitos, 92 % espera de archivo, 95 % sustitución, 98 % inicio, 100 % completado. No es una estimación temporal. Helper independiente crea su icono antes de cerrar Qt y restaura el modo de inicio; Windows puede colocar el icono temporal en el menú de desbordamiento. No aparece una ventana de éxito en bandeja, salvo avisos necesarios (p. ej. UAC o error). La actualización inicial 1.4.4 → 1.4.5 aún usa el actualizador anterior.
- Observación NAS sin bloquearse en detección USB; lectura de telemetría con permiso de compartir borrado/sustitución en Windows; estado de heartbeat independiente del inventario y de la sonda de bloqueo. Se indica actividad anunciada sin confirmar cuando no se demuestra la ocupación exclusiva; no se concede autorización de escritura por el heartbeat. Se preserva el último inventario válido durante escaneos y se muestran sus marcas temporales/diagnóstico. Consultas de observador cada 2 s aproximadamente si espera disco; heartbeat del escritor cada 3 s, publicación del inventario cada 5 s aproximadamente o al finalizar, sujetos a latencia SMB.
- Velocidades de copia y verificación diferenciadas, última medición persistente local, media móvil y estimación total de escritura + lectura NAS. No incluye esperas, reintentos, lecturas auxiliares ni material futuro. Se marca `última` cuando es histórica.
- Árbol completo de carpetas, expansión por perfil persistente, datos de carpetas padre agregados sin duplicar total global. Filtro `Solo NAS` para registros de verificación previos ausentes de un inventario completo del origen; no equivale a una auditoría de todos los archivos del NAS ni a una nueva comprobación de hashes. Conflictos destacados. Se conservan los parciales y el material original.

## Aplicar y verificar

```powershell
Set-Location C:\Projects\BackupDesk
$zip = "$HOME\Downloads\OperaGX\BackupDesk-1.4.5.zip"
Expand-Archive -Path $zip -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git add -A
git diff --cached --stat
git commit -m "feat: improve remote monitoring, metrics, folder tree and update UX"
git push origin main
gh run watch --exit-status
```

Validación local: 150 pruebas correctas, 1 módulo omitido (Qt no disponible). Se añaden pruebas Qt y un ejercicio real del helper PowerShell con ejecutables desechables en Windows CI; ejecución pendiente. No se ha probado la interfaz gráfica ni la bandeja real en este entorno. La prueba entre dos ordenadores sigue siendo necesaria.

## Prueba real de bloqueo SMB aislado

Copiar `tools/smb-lock-check.ps1` a ambos ordenadores. Desde PowerShell sin elevar, equipo A:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\smb-lock-check.ps1 -Mode Hold -Share '\\192.168.1.42\the33' -ProbeId 'test-145-01' -Seconds 90
```

Durante esos 90 segundos, equipo B (con el mismo identificador):

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\smb-lock-check.ps1 -Mode Probe -Share '\\192.168.1.42\the33' -ProbeId 'test-145-01'
```

Debe indicar OCUPADO mientras A mantiene el bloqueo y LIBRE después. La carpeta de prueba `.backup-desk-smb-probe-test-145-01` es independiente de los respaldos y puede eliminarse manualmente al terminar. Para repetir, utilizar un identificador nuevo. La sonda no utiliza la aplicación instalada ni requiere Python. No reemplaza una prueba de continuidad real con el SSD y las copias verificadas.

## Publicación

Después de CI, etiquetar v1.4.5 y generar borrador. Auditar el ZIP y SHA-256, reutilizar los archivos fuente de Qt/PySide6 de la 1.4.4 únicamente si las versiones y hashes siguen siendo los mismos; adjuntarlos al nuevo borrador. Conservar las condiciones de distribución de la 1.4.4 y su revisión de fuentes correspondiente. No publicar si falla CI. No reinstalar manualmente: verificar primero que ambos equipos migran automáticamente; el nuevo comportamiento completo del actualizador se observará en una actualización posterior desde 1.4.5.
