# Backup Desk 1.4.7 — monitor NAS y selección nativa

Parche incremental para la versión pública 1.4.6 (commit de referencia
`f20798f48b73f7225eaf4c384577070af23497dd`, incluido el correctivo de smoke test).
Extraer directamente en la raíz del repositorio. No requiere reinstalar dependencias.

## Cambios

- El monitor de solo lectura recupera la consulta de atributos mediante
  `GetFileAttributesW` cuando el `lstat()` de Windows falla con errores compatibles
  con SMB antiguo, como WinError 6. Rechaza puntos de reanálisis y no continúa si
  ambas consultas fallan. Reintenta lecturas de estado transitorias, sin alterar
  el mecanismo de publicación, los manifiestos o la autorización de escritura.
- Heartbeat visible aunque el inventario de la misma sesión sea algo más reciente.
  El estado activo sigue exigiendo confirmación del bloqueo exclusivo SMB; si la
  prueba del bloqueo no puede realizarse se identifica explícitamente el motivo.
  Los valores históricos no se presentan como telemetría confirmada en directo.
- Selección nativa Fusion de filas, sin el delegado de color personalizado de
  1.4.6. Click fuera de una fila, en el espacio vacío de la tabla, en otra zona
  de la aplicación o desactivación de ventana/aplicación limpia la selección.
  El refresco no vuelve a seleccionar una fila descartada. Alturas mínimas del
  árbol: 28/24/20 px lógicos para el primer/segundo/resto de niveles.
- Título sin sufijo duplicado de Qt. Se conserva el nombre de producto y la
  versión de ambos ejecutables, además del actualizador de 1.4.5/1.4.6.

## Aplicar y verificar

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive "$HOME\Downloads\OperaGX\BackupDesk-1.4.7.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git add -A
git diff --cached --stat
git commit -m "fix: legacy SMB telemetry and native table selection"
git push origin main
```

Comprobar el workflow Windows del commit recién enviado antes de etiquetar.
Después seguir el procedimiento habitual de tag, compilación, auditoría de ZIP,
SHA-256, ocho assets del borrador y publicación manual. No mover tags publicados.

## Pruebas y aceptación

171 pruebas no gráficas superadas en Linux; módulo Qt omitido porque PySide6 no
está disponible en el entorno local de preparación. CI Windows debe ejecutar
las pruebas Qt y la distribución empaquetada. El fallo `lstat()` se simuló;
la compatibilidad con el servidor SMB real y la apariencia exacta en Windows
no se han podido verificar aquí.

1. Dejar PC1 en ventana y PC2 en bandeja, ambos en 1.4.6, con actualizaciones
   automáticas activadas. No pulsar Buscar actualizaciones tras publicar 1.4.7.
2. Observar el progreso del actualizador y la restauración de los estados.
   Si PC1 copia un archivo, el drenaje debe esperar el final del archivo.
3. Con el SSD en PC1 y el respaldo en curso, PC2 debe mostrar el heartbeat,
   inventario, velocidad, fase actual, gráfico y ETA remotos. Comparar ambos
   ordenadores y revisar el tooltip del pie si aparece un error de monitor.
4. Confirmar las tres alturas, el estilo nativo de selección por fila y que un
   clic fuera de una fila o un cambio a otra aplicación no restaura la selección
   durante refrescos. Confirmar título «Backup Desk · 1.4.7» sin duplicación.
5. No tocar archivos de metadatos, manifiestos, checkpoints ni bloqueos de la NAS.
