# Backup Desk 1.5.2 — Observadores independientes

Base: 1.5.1, commit `d4e90f0`. ZIP incremental con raíz directa. Sin nuevas dependencias.

## Arquitectura

- El observador no consulta ni adquiere el bloqueo global del escritor. El bloqueo sigue siendo obligatorio para modificar datos, catálogo, políticas y ejecutar decisiones. La telemetría anuncia actividad, no demuestra propiedad del bloqueo.
- `status.json` y `activity.json` se publican atómicamente mediante temporales distintos. Los lectores Windows permiten compartir lectura, escritura y borrado también en la ruta de compatibilidad. Si una operación falla se conserva el último inventario válido; no se leen temporales ni se autoriza ninguna acción destructiva a partir de telemetría.
- Los estados nuevos llevan identidad del proyecto. Las lecturas de identidad, inventario y actividad son independientes. Una lectura reciente de inventario completo no se invalida solo por edad respecto al heartbeat; una publicación explícitamente pendiente o una lectura fallida sí impide editar hasta confirmar el estado. Los estados antiguos sin identidad todavía necesitan el marcador. No mezclar versiones de prueba.
- La bandeja de solicitudes utiliza lecturas compartibles y su bloqueo corto independiente solo al enviar. Las acciones conservan la protección previa de revisión, token, manifiesto, origen y lease real.
- Consultas de estado cada 2 s en condiciones normales, identidad y directorio cada 30 s, bandeja de UI cada 5 s sin solicitudes / 2 s con solicitudes. Un único I/O pendiente por canal y enfriamiento acotado tras consultas lentas/fallidas. Escaneo periódico de un escritor en reposo a 60 s, descubrimiento local cada 5 s, consulta de solicitudes independiente cada 2 s. Conflictos pendientes no fuerzan escaneos completos cada 2 s.
- Reintentos acotados del catálogo por EINVAL/EBADF con comprobación del lease antes de volver a leer. Una lectura ambigua no se convierte en ausencia de manifiesto. El cierre y la reanudación conservan las garantías anteriores.
- Cabecera de selección: objetivo capturado al pulsar, aplicado una vez al soltar. Se evita la doble entrega QWindow/QWidget. El indicador de última celda reutiliza la primitiva de foco de Qt; el aspecto final depende del estilo activo.

## Aplicar y validar

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive -Path "$HOME\Downloads\OperaGX\BackupDesk-1.5.2.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -X faulthandler -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Pytest ha fallado: $LASTEXITCODE" }
```

```powershell
git status --short
git diff --check
git add -A
git diff --cached --stat
git commit -m "fix: decouple observers from writer locking and reconcile requests independently"
git push origin main
gh run watch --exit-status
```

## Aceptación

- Cerrar ambas instancias de prueba anteriores antes de usar el mismo candidato, mantener la configuración aislada y el respaldo sintético. No publicar los borradores 1.5.0/1.5.1 ni utilizar material real.
- Con PC1 copiando un archivo sintético, abrir PC2 y observar progreso/conflictos. Confirmar que no hay consultas al lock desde PC2, ni pérdida del estado al cambiar de heartbeat. Comparar registros con PC2 cerrado y abierto.
- Resolver los dos conflictos existentes desde PC2, conservar uno y eliminar el otro. Confirmar el bloqueo de acciones pendientes y la desaparición sincronizada tras publicación. Probar también cambios de políticas en ambos equipos.
- Verificar selección de cabecera con ramas contraídas, foco residual, clic en espacio vacío y coherencia de estilo; Qt/Windows requiere aceptación visual real.
- Verificar desconexiones únicamente con material sintético; no borrar el archivo lock, no forzar desbloqueo. No se garantiza que una NAS o una llamada SMB bloqueada respondan en un plazo fijo. El parche no modifica la infraestructura ni demuestra que Samba esté libre de errores.
- Tras CI Windows, generar el borrador 1.5.2, auditar artefactos y validar antes de publicar.
