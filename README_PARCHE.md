# Backup Desk — 1.5.0-A (desarrollo)

Base: 1.4.10, CI validado por el usuario (083fda4). No es una release. La versión interna sigue siendo 1.4.10 hasta terminar la 1.5.0.

## Incluido

- Modelo de políticas compartidas y migración explícita de marcador a esquema 2, que los escritores 1.4.x antiguos rechazan. Las reglas se guardan en archivos `.bckignore` inmutables, direccionados por SHA-256, en los metadatos de destino. El marcador es el punto de commit; una actualización concurrente obsoleta se rechaza.
- Interpretación de reglas de exclusión e inclusión de `.bckignore`, precedencia sobre `.gitignore` anidados y exploración sin podar los directorios que puedan contener excepciones. Patrones sensibles a mayúsculas/minúsculas. El origen no se modifica. Los enlaces y metadatos reservados no se incluyen mediante excepciones.
- Reconciliación retroactiva no destructiva, utilizando los manifiestos previos y el SHA-256 del origen para identificar candidatos a movimientos o duplicados. Un candidato nuevo permanece pendiente en vez de copiarse otra vez. El destino antiguo y los parciales se conservan. Una coincidencia de contenido no prueba por sí sola el movimiento real; antes de una futura operación debe verificarse también el destino y el bloqueo.
- Exclusiones históricas no contadas como eliminaciones. Escaneos incompletos no generan un plan de eliminaciones.
- Dependencia pathspec 1.1.1, MPL-2.0; avisos y enlaces de fuentes actualizados. La prueba de distribución congelada comprueba la ejecución del backend.

## Pendiente antes de la release 1.5.0

- Ejecutor transaccional con recuperación de movimientos, duplicados y parciales, sustituciones verificadas y eliminaciones. Protección efectiva frente a escritores antiguos y revalidación de decisiones y políticas bajo el bloqueo del proyecto. No se han activado estas operaciones.
- Editor del `.bckignore` y opciones de políticas al crear/editar perfiles. En esta fase solo existe el API interno de políticas; no hay editor ni selector gráfico.
- Árbol de conflictos desde la raíz en Avisos y errores, selección múltiple, ordenación, desplegables y acciones colectivas; conflictos automáticos de solo lectura y reevaluación dinámica de decisiones. Historial compartido y gestión de errores.
- Validación de Windows/Qt, auditoría de distribución y prueba real entre ordenadores. Verificar los casos de cambios de red y desconexiones de la 1.4.10.

## Aplicar solo al código de desarrollo (no ejecutar con datos reales)

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive -Path "$HOME\Downloads\OperaGX\BackupDesk-1.5.0-a.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pip install pathspec==1.1.1
if ($LASTEXITCODE -ne 0) { throw "Instalación fallida: $LASTEXITCODE" }
.\.venv\Scripts\python.exe -X faulthandler -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Pytest ha fallado: $LASTEXITCODE" }
```

La suite Linux reconstruida ha pasado 205 pruebas, 2 omitidas (Qt y Win32 específico). No se ha ejecutado la aplicación contra la NAS ni probado el empaquetado Windows. No etiquetar ni publicar hasta terminar las fases pendientes.
