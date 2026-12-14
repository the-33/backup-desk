# Backup Desk 1.5.3 — Contención de E/S, recuperación e icono de Windows

Base: commit `82084eaad8425f7b017798eeaf367ee4c68bddcf` (1.5.2). Extraer directamente en la raíz del proyecto principal, no en el worktree diagnóstico. No aplicar el diagnóstico 1.5.2 por separado: ya se incorpora su instrumentación. Se ha reconstruido la base desde los parches conservados; `PATCH_BASE_153.json` permite verificar el contenido base de los archivos que se reemplazan (SHA-256 con CRLF normalizado a LF). No sobrescribir modificaciones locales. No contiene archivos de respaldo reales, perfiles, ejecutables, dependencias ni credenciales.

## Cambios

- Máximo dos operaciones asíncronas de lectura consultiva simultáneas por ruta de respaldo normalizada y proceso; los canales del motor y el sondeo de solicitudes de la UI comparten el presupuesto. No se crean hilos extra esperando permiso. Otros destinos conservan su independencia. Una operación del sistema operativo no puede cancelarse de forma portable; si ambas están bloqueadas, se conserva la interfaz y los últimos datos conocidos. No es un bloqueo distribuido ni limita las operaciones transaccionales del escritor.
- Reintentos de lecturas lentas: para los canales de 2 segundos, enfriamiento máximo de 8 segundos tras la finalización, frente a los 30 anteriores. Los canales de consulta menos frecuente conservan su cadencia mínima. Se descartan resultados de claves obsoletas aunque la clave vuelva al mismo valor.
- Validación de los ancestros comunes una sola vez por búsqueda de metadatos; cada candidato sigue validándose. En un escaneo, si un directorio ya existe y ha pasado la comprobación, no se vuelve a crear. La creación real y las transacciones mantienen las validaciones anteriores. No se cachea autorización para escribir.
- Preparación local de decisiones desde inventarios remotos completos, con identidad coincidente, aunque estén atrasados. Se bloquea el envío si la bandeja es conocida como no confirmada; el envío relee los tokens/revisión y la ejecución revalida el origen. Identidad explícitamente incorrecta, reconciliación incompleta y solicitudes activas siguen bloqueando cambios incompatibles. Indicación de decisiones procesadas cuando el inventario contiene la confirmación correspondiente; no retirar solicitudes hasta completar la confirmación existente.
- Diagnóstico local opt-in `BACKUPDESK_IO_DIAG=1`: cuatro segmentos JSONL rotativos de hasta 16 MiB por proceso. Desactivado por defecto. Los registros de sesiones anteriores no se eliminan automáticamente. No se publican en el almacenamiento compartido. La instrumentación no registra contenido de archivos y preserva los códigos nativos de error.
- Icono del menú Inicio: la 1.5.2 contiene recursos RT_ICON en BackupDesk-core.exe pero no en el lanzador BackupDesk.exe. El proceso de build extrae el grupo existente, lo incorpora al lanzador de .NET y verifica los recursos de ambos. El instalador define IconLocation explícitamente; el actualizador futuro repara el acceso directo existente si apunta al lanzador instalado. Una actualización desde un cliente anterior usa inicialmente su propio helper; si la caché de Windows conserva el icono anterior, reparar el acceso directo o ejecutar el instalador.

No cambia el protocolo de metadatos, SHA-256, checkpoints, bloqueo exclusivo, recuperación transaccional, detección de movimientos ni políticas de eliminados/modificados de 1.5.x. Se conserva la publicación atómica, incluida la frecuencia existente del inventario, para no alterar su confirmación. No se ha demostrado una causa única de los bloqueos; esta versión reduce la contención consultiva y mejora su tolerancia, no garantiza que desaparezcan los timeouts del sistema operativo.

## Validación y publicación

1. Aplicar sobre main limpio en el commit base. Ejecutar Pytest en Windows (incluidas las pruebas Qt). No crear tag si falla la suite o CI.
2. Revisar cambios, commit, push. La CI de Windows compila y verifica ambos ejecutables, icono, instalador y paquete. Tras CI correcta crear `v1.5.3`; el workflow genera una release en borrador, no pública.
3. Verificar los checksums, manifiesto de dependencias, procedencia de fuentes y archivos del paquete y del instalador. Revisar licencias como en 1.5.2.
4. Instalar/extractar el candidato aislado en ambos equipos. Con ambas instancias reales funcionando, verificar monitorización, resolución remota y coherencia de las políticas, ejecutar un movimiento y eliminación/conservación en el entorno de pruebas, comprobar un archivo grande y una desconexión controlada/reanudación si es viable. Verificar icono del acceso directo en instalación de prueba. No declarar resuelto el bloqueo de almacenamiento por una sola prueba sin incidencia.
5. Publicar únicamente la release auditada y validada. Cerrar ambos clientes anteriores antes de utilizar el respaldo real; actualizar ambos, conservar los perfiles y metadatos existentes. Revisar las políticas de movimientos y eliminados antes de actuar. No habilitar eliminación automática para La Espiral hasta revisar las discrepancias reales. Conservar los borradores anteriores sin publicar.

Pruebas locales Linux: 277 aprobadas, 3 omitidas (incluida la suite Qt y pruebas específicas de plataforma). Validación real de Windows, SMB, compilación .NET/PyInstaller, instalador y dos equipos pendiente. Sin dependencias nuevas. Las pruebas existentes de movimientos, duplicados, eliminados, interrupciones y recuperación forman parte de la suite.


## Corrección de rotación diagnóstica (1.5.3)

Aplicar sobre el parche 1.5.3 ya extraído, antes del commit/tag de publicación. La versión sigue siendo 1.5.3.

- Cada segmento JSONL incorpora un UUID; la creación sigue siendo exclusiva (`xb`) y reintenta colisiones sin sobrescribir ni adoptar archivos ajenos.
- Se conserva el límite de cuatro segmentos de 16 MiB por proceso, el registro local y la tolerancia a fallos del diagnóstico.
- Prueba de regresión con reloj congelado: el código anterior reproduce `FileExistsError`; la corrección pasa. Prueba adicional de colisión deliberada con archivo preexistente.
- Validación Linux sobre el proyecto reconstruido a partir de los parches: 278 pruebas superadas, 3 omitidas (Windows/Qt). Pendiente la suite Windows, CI y auditoría de la release.
- No se modifica la lógica de respaldo, las políticas, el protocolo ni las dependencias.

Extraer en la raíz del proyecto y ejecutar `python -X faulthandler -m pytest -q` con el entorno virtual habitual. No publicar si hay fallos.
