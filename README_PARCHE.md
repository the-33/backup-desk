# Backup Desk — 1.5.0, fase C (desarrollo)

Base obligatoria: 1.5.0-b validada en CI. Versión interna todavía 1.4.10. No etiquetar ni distribuir esta compilación; no ejecutar contra La Espiral.

## Motor de políticas y conflictos
- Eliminados: preguntar (predeterminado), conservar o eliminar automáticamente. Modificados: conservar ambas versiones (predeterminado), preguntar o sustituir. Reevalúa los manifiestos históricos tras un escaneo completo, después de reconciliar movimientos y exclusiones.
- `conflict_rows` en el inventario compartido contiene ruta, tipo, acción, estado, editabilidad, tamaño, modificación y token. Las conservaciones automáticas permanecen visibles; las decisiones manuales resueltas se retiran. Los tokens incluyen revisión de política y manifiesto; las decisiones obsoletas se invalidan. Los cambios solo se aplican cuando el motor tiene acceso al origen y al bloqueo exclusivo.
- API `submit_decision` requiere bloqueo exclusivo; registra intención, no ejecuta la acción por sí misma. `save_policy` admite revisión esperada para detectar edición concurrente. La fase D conectará las llamadas a la interfaz y organizará su ejecución sin bloquear Qt. No hay todavía un controlador de solicitudes desde un observador mientras otro equipo tenga el bloqueo.

## Operaciones y límites
- Para eliminación de un manifiesto normal, se comprueba la ausencia del origen y SHA-256 del respaldo, se persiste `operations/pending.json`, se traslada la copia a recuperación, se retira el manifiesto y se confirma el historial antes de retirar la copia de recuperación.
- Para sustitución se verifica completamente la nueva versión antes de desplazar la anterior. Se comprueba el manifiesto nuevo y el contenido publicado; tras la confirmación del historial se retira el original de recuperación si está acreditado por el manifiesto. En variantes antiguas cuyo manifiesto solo acredita el archivo de conflicto, el original desplazado se conserva en `operations/recovery/` por seguridad. No se eliminan historiales de versiones preexistentes automáticamente.
- Si un eliminado tiene un manifiesto de conflicto con varias versiones, o un destino a sustituir carece de manifiesto, se bloquea la operación y queda visible para revisión; no se destruye contenido sin acreditar. No se limpia todavía el conjunto de duplicados, parciales obsoletos, directorios vacíos ni los históricos de versiones.
- Se recupera cualquier intención antes de un nuevo escaneo bajo una sesión nueva; las operaciones ya iniciadas deben completarse antes de editar la política. No se debe borrar manualmente el registro de intención. Marcador compartido schema 2 con revisión, incompatible con clientes públicos antiguos y con lectores de política de fases A/B anteriores.
- Se conservan exclusión mutua, checkpoints y verificación independiente. Las pruebas de interrupción simulan fallos de software/E/S; no certifican recuperación ante pérdida eléctrica ni garantías de persistencia del servidor.

## Validación
235 pruebas correctas y 2 omitidas por plataforma (Qt y Win32) en Linux, sobre la base reconstruida de los parches. 21 casos nuevos respecto a la fase B. Pendientes: Windows, CI, fase D (árbol, selección múltiple, editor y configuración), limpieza y validación integral antes de publicar.

## Aplicación
Extraer en la raíz sobre fase B. Sin dependencias nuevas. Ejecutar `python -X faulthandler -m pytest -q`; revisar y hacer commit/push tras pruebas correctas. No crear tag ni release aún.
