# Backup Desk — 1.5.0, fase D (desarrollo)

Base obligatoria: 1.5.0-c validada en CI. Versión interna todavía 1.4.10. No etiquetar ni distribuir esta compilación; no ejecutar contra La Espiral hasta terminar la fase E y actualizar ambos clientes.

## Interfaz
- Pestaña existente «Avisos y errores», con subpestañas «Conflictos» y «Avisos técnicos». Árbol desde la raíz, carpetas expandibles, columnas ordenables sin filtros y desplegables de acción. Ctrl/Shift/Ctrl+A, casillas de selección y aplicación recursiva a carpetas; las acciones se propagan a los elementos seleccionados compatibles. Las filas automáticas y los movimientos ambiguos son de solo lectura.
- Preparar acciones no modifica el destino. «Aplicar decisiones» solicita confirmación y envía el lote al almacenamiento. Una fila solo desaparece cuando el inventario completo ya no refleja el conflicto; las discrepancias automáticas conservadas siguen visibles. La expansión, selección, scroll y decisiones preparadas se conservan durante refrescos y cambios de perfil en la sesión. Las decisiones preparadas caducan si cambian sus tokens/revisiones. Los inventarios incompletos conservan las filas anteriores en solo lectura.
- El diálogo de creación/edición incorpora «Comportamiento y exclusiones»: políticas de modificados y eliminados, movimientos automáticos, toggle de .gitignore anidados y editor del .bckignore compartido. Se valida sintaxis y se permite probar una ruta relativa contra .bckignore; las reglas Git se evalúan durante el escaneo, no en la previsualización. Los cambios destructivos requieren confirmación explícita y se aplican retroactivamente. Si el destino no está disponible, los ajustes compartidos no se editan.

## Solicitudes compartidas
- La interfaz registra intenciones inmutables en `requests/inbox/` de los metadatos del respaldo, sin tomar el bloqueo del escritor. El escritor con origen y bloqueo exclusivo las recoge después de recuperar transacciones y antes de un escaneo completo. En una copia activa se consulta entre archivos, no se interrumpe el archivo en curso. Si no hay escritor/origen, las solicitudes esperan a que esté disponible. La UI admite una solicitud en vuelo por perfil y conserva sus identificadores localmente.
- `requests/results/` confirma registro o rechazo, no éxito de la mutación. El motor revalida políticas, revisión, tokens, origen y destino, y ejecuta las operaciones con las garantías de la fase C. Un cambio de política invalida decisiones obsoletas; no se autoriza ninguna eliminación desde una mera observación remota. La revisión de política de una solicitud aplicada permite reconocer un commit si se corta la conexión antes del acuse.
- Sin dependencias nuevas. Conserva los bloqueos, SHA-256, checkpoints y las protecciones de protocolo. No usar simultáneamente clientes anteriores después de migrar el marcador a schema 2.

## Validación
244 pruebas correctas y 2 omitidas por plataforma (Qt y Win32) en Linux sobre la base reconstruida de los parches. 9 regresiones de motor nuevas, más 4 pruebas Qt añadidas pendientes de ejecución en Windows/CI. No se pudo instalar PySide6 en este entorno; no se ha verificado el renderizado ni las interacciones reales del árbol aquí. `compileall` correcto. Pendientes: verificación Windows y Qt, limpieza segura de parciales/directorios, casos ambiguos y versiones históricas conservadoras, revisión final, migración y validación real multi-cliente.

## Aplicación
Extraer en la raíz sobre fase C. Ejecutar `python -X faulthandler -m pytest -q`; revisar y hacer commit/push tras pruebas correctas. No crear tag ni release aún.
