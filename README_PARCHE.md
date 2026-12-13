# Backup Desk 1.5.0 — Fase E / candidato a release

Base obligatoria: 1.5.0-d, aplicada y validada en CI. Este parche incremental cambia la versión interna de 1.4.10 a 1.5.0 e integra la revisión final de reconciliación y limpieza. No contiene binarios; extraer en la raíz del proyecto.

## Cambios finales
- Los movimientos únicos por SHA-256 se recuperan mediante intención persistente. Si la ruta nueva ya contiene una copia idéntica (duplicado publicado por versiones anteriores), se desplaza la copia redundante, se confirma el nuevo manifiesto y el historial, y solo entonces se retira la copia redundante comprobada. Tras una interrupción de limpieza se revalida el destino y el historial; si el destino no coincide, se conserva la copia recuperable y se bloquea la operación.
- Parciales de rutas implicadas: solo se retiran los que coinciden byte a byte con un prefijo del archivo verificado; se mantienen parciales distintos o desconocidos. No se realiza un barrido global de parciales. Se retiran únicamente los directorios antecesores vacíos que ya no existen en el origen, nunca directorios con otros archivos ni directorios aún presentes en origen.
- Los cambios exclusivamente de mayúsculas/minúsculas se marcan para revisión, evitando una segunda publicación con la misma clave de manifiesto. No se automatizan esos renombrados en esta versión, ni movimientos ambiguos. Las eliminaciones con historiales antiguos insuficientemente acreditados siguen bloqueadas, y los originales desplazados sin hash histórico se conservan en recuperación. No borrar manualmente los metadatos ni sus copias de recuperación.
- Documentación actualizada: políticas compartidas, exclusiones, decisiones de observadores, migración de protocolo y limitaciones de seguridad. Se conserva la independencia de transporte y de almacenamiento de 1.4.10.

## Validación
- 250 pruebas superadas y 2 omitidas por plataforma (Qt y Win32) en Linux sobre el proyecto reconstruido con los ZIP anteriores. Seis nuevas pruebas de motor respecto a fase D: parcial incompatible, recuperación tras retirar duplicado, cambio de capitalización, destino cambiado después de commit, directorio aún presente y escenario conjunto de migración/movimiento/eliminación/exclusión/solicitud de política. Dos pruebas existentes se adaptan a la nueva limpieza segura.
- `compileall` y `git diff --check` correctos. No se ha ejecutado Windows/Qt ni la NAS real en este entorno. El CI de fase D fue confirmado por el usuario; el candidato final aún debe superar Windows/CI.
- No hay dependencias nuevas respecto a fase D. La release 1.5.0 incorpora pathspec 1.1.1 (MPL-2.0), ya añadido en fase A. La auditoría de distribución debe revisar su licencia y fuente correspondiente, además de los binarios y demás avisos habituales.

## Aplicación y publicación
1. Extraer sobre fase D y ejecutar `python -X faulthandler -m pytest -q` en el entorno habitual.
2. Revisar, hacer commit y push; comprobar CI de main.
3. Antes de publicar, probar un respaldo aislado con archivos sintéticos en Windows (preferiblemente ambos equipos), incluyendo movimiento, selección múltiple, política automática, exclusiones y una interrupción de red. No usar metraje como primera prueba de las operaciones destructivas.
4. Solo con CI correcto, crear el tag anotado `v1.5.0`, compilar la release draft y auditar los artefactos. No publicar el borrador sin revisión de distribución.
5. Actualizar todos los clientes del mismo proyecto antes de reanudarlo. Cerrar los clientes antiguos, conservar una copia independiente de los datos y usar las políticas conservadoras inicialmente. La primera política/decisión/movimiento puede migrar el marcador a schema 2; no revertirlo manualmente. Los clientes anteriores no deben escribir en un proyecto migrado. No borrar ni recrear el respaldo existente.
