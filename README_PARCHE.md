# Backup Desk — 1.5.0, fase B (desarrollo)

Base obligatoria: parche 1.5.0-a validado. Versión interna todavía 1.4.10. No etiquetar ni distribuir esta compilación contra respaldos reales.

## Cambios
- El motor ejecuta coincidencias únicas de movimientos históricos bajo bloqueo exclusivo, tras verificar SHA-256 del origen y del respaldo anterior; la publicación es sin sobrescritura y se comprueba el contenido en la nueva ruta.
- Intención persistente `moves/pending.json` dentro de los metadatos del proyecto. Se recupera antes de escanear tras readquirir el bloqueo. Se registra primero el manifiesto nuevo y luego se retira el anterior; el historial queda en `moves/history/`.
- En duplicados ya publicados, la copia redundante se traslada a `moves/duplicates/<id>/` (sin borrarla). El espacio ocupado no se recupera todavía. No tocar manualmente estos archivos ni los registros de intención.
- Se conservan parciales y checkpoints antiguos, así como directorios vacíos. Los casos ambiguos, colisiones de contenido y manifiestos de versiones no se reconcilian automáticamente. No se cubren renombrados exclusivamente de mayúsculas/minúsculas en esta fase.
- La primera operación migra el marcador del proyecto a esquema 2 antes de cambiar rutas; los clientes públicos antiguos no podrán escribir. No restaurar manualmente el esquema anterior.
- No se habilitan todavía políticas destructivas de eliminación o sobrescritura ni la interfaz de decisiones. Sigue pendiente su implementación y validación conjunta.

## Validación
Pruebas locales Linux sobre la base reconstruida: 214 correctas, 2 omitidas por plataforma (Qt y Win32). Las pruebas de interrupción son simuladas; no certifican persistencia ante caída eléctrica ni comportamiento de una NAS real. Ejecutar pytest en Windows y CI. No usar la compilación de desarrollo en La Espiral.

## Aplicación
Extraer en la raíz del repositorio sobre fase A. No hay nuevas dependencias. Ejecutar `python -X faulthandler -m pytest -q`, revisar diferencias y realizar commit/push únicamente tras las pruebas correctas.
