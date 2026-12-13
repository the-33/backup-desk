# Backup Desk 1.5.1 — Parche de validación

Base: 1.5.0, commit validado `3c49a1d`. ZIP incremental con raíz directa. No hay nuevas dependencias.

## Cambios

- Peticiones compartidas: encolada → registrada → reconciliada → inventario publicado. El acuse inicial no desbloquea acciones. El escritor conserva el archivo de solicitud hasta publicar una confirmación reconciliada. Un fallo en la publicación conserva la solicitud para recuperar la confirmación.
- Un único envío compartido pendiente por perfil. La cola se consulta durante reposo y entre archivos, sin interrumpir una transferencia en curso. El estado de la bandeja se consulta fuera del hilo Qt con un único trabajo por perfil.
- Política solicitada visible en solo lectura en ambos equipos hasta confirmación. Acciones solicitadas visibles y deshabilitadas con estados explícitos. Las solicitudes se revalidan con origen, revisión de política y manifiesto; no son autorizaciones directas de borrado.
- Estilo de selección compartido, marcador inactivo con borde y tinte, clic en espacio vacío borra selección e índice actual. Cabecera de conflictos con casilla de seleccionar todo, incluso ramas contraídas; expansión/contracción global también en Carpetas.
- Inventario remoto con intervalo de consulta de 2 s (si no hay una consulta en curso). Lectura transitoria de project.json: hasta 3 intentos con descriptor nuevo y comprobaciones de identidad y lease. No se suprimen errores persistentes ni se cambia SMB.

## Aplicar

Cerrar las dos instancias aisladas 1.5.0 antes de probar 1.5.1. No mezclar escritores/observadores de los dos candidatos en el mismo respaldo. No publicar el borrador v1.5.0 ni usar aún el candidato contra La Espiral.

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive -Path "$HOME\Downloads\OperaGX\BackupDesk-1.5.1.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -X faulthandler -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Pytest ha fallado: $LASTEXITCODE" }
```

```powershell
git status --short
git diff --check
git add -A
git diff --cached --stat
git commit -m "fix: coordinate shared requests and unify table interaction"
git push origin main
gh run watch --exit-status
```

## Aceptación antes de publicar

1. Reutilizar el perfil sintético NAS, con ambas instancias actualizadas al mismo candidato y políticas Preguntar. Crear dos archivos nuevos, verificar las copias y eliminarlos del origen.
2. Enviar desde PC2 eliminar uno y conservar otro. Observar desde ambos equipos: acción seleccionada, estado de envío/revalidación, combos y botones bloqueados hasta confirmar inventario. Verificar los resultados físicos y que desaparezcan las filas resueltas en ambos.
3. Con escritor al día y sin cambios en el origen, editar políticas desde PC2. Comprobar que ambos muestran los valores solicitados en solo lectura y que el escritor inicia reconciliación sin esperar el ciclo completo. Repetir desde PC1.
4. Probar casilla cabecera, selección Ctrl/Shift, desplegables colectivos y ramas contraídas; clic fuera conserva solo marcador de la celda anterior, clic en hueco de la tabla borra todo. Expandir/contraer en Carpetas y Conflictos.
5. Comprobar comportamiento ante una espera o interrupción usando solo material sintético. No forzar desbloqueo, no borrar metadatos. No se garantiza latencia fija ante una llamada SMB bloqueada.
6. Revisar CI Windows/Qt, auditar nuevo borrador v1.5.1 y completar aceptación antes de publicación. El tag v1.5.0 se conserva sin publicar.

## Límites

El protocolo de archivo y verificación no cambia; no se ha probado físicamente la NAS ni ejecutado Qt en el entorno de preparación. El reintento de lectura trata el síntoma EINVAL/EBADF, no demuestra que la causa subyacente del servidor SMB esté corregida. Se mantiene la protección frente a movimientos ambiguos e historiales sin hashes suficientes.
