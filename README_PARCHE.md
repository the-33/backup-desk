# Backup Desk 1.4.7 — correctivo del filtro de eventos Qt

Aplicar sobre el parche 1.4.7 ya extraído. No cambia la versión ni afecta al
motor de respaldo, telemetría SMB, estimaciones, actualizador o estilos.

## Corrección

El filtro global `TableSelectionGuard` podía seguir recibiendo eventos al
cerrarse/destruirse sus objetos Qt, cuando sus atributos Python ya no estaban
presentes. Ahora solo procesa los tipos de evento relevantes, consulta una
referencia débil a la tabla, verifica la validez de los objetos Qt y se retira
explícitamente al destruirse la tabla. No se suprimen las excepciones mediante
un `except` genérico. Se conserva el comportamiento de selección y deselección.
Se añaden pruebas del atributo ausente, desactivación, destrucción del objeto
y cierre del intérprete en un proceso separado.

## Aplicar (bloque independiente)

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive "$HOME\Downloads\OperaGX\BackupDesk-1.4.7-qt-guard-fix.zip" -DestinationPath . -Force
```

## Validar (antes de cualquier commit)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Pytest ha fallado. No continuar." }
```

Debe terminar sin excepciones de callbacks Qt, incluso después del resumen de
pytest. Tres nuevas pruebas gráficas; el entorno local no tiene PySide6, por
lo que la regresión gráfica debe verificarse en Windows. No generar el tag
hasta comprobar el resultado y CI. Seguir los pasos de publicación habituales
solo después de validar cada fase.
