# Backup Desk · actualización 1.3.4

Proyecto completo con raíz directa para aplicar sobre 1.3.3 (también si la compilación anterior falló). Conserva perfiles, parciales, checkpoints, configuración y manifiestos de la NAS.

## Instalación

Cierra Backup Desk desde la bandeja del sistema.

```powershell
Set-Location C:\Projects\RodajeBackup
$zip = "$HOME\Downloads\OperaGX\BackupDesk-1.3.4.zip"
Expand-Archive -Path $zip -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q tests/test_ui.py::test_tray_badge_visible_at_native_sizes
```

Si la prueba específica pasa, ejecuta el instalador normal (incluye todas las pruebas):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -Rebuild
```

## Cambios

- El piloto se rasteriza directamente a tamaños nativos de 16, 20, 24, 32, 40, 48 y 64 píxeles. El anillo claro y el borde oscuro conservan píxeles opacos; se elimina el suavizado de los anillos que podía mezclar todos los píxeles de contraste.
- Se conserva la prueba Qt estricta y se amplía con el borde oscuro y el tamaño de 40 px. Siete pruebas nuevas verifican la geometría sin Qt.
- No se cambia el motor ni la deduplicación de notificaciones de 1.3.3.

## Validación

93 pruebas no gráficas superadas en Linux; módulo Qt omitido por ausencia de PySide6. La prueba Qt que falló en Windows debe validarse en el equipo antes de dar por resuelto el error. No se recomienda saltar pruebas. Si pasa todo, comprueba el piloto visualmente en la bandeja de Windows.

## Commit

```powershell
git status --short
git add .
git commit -m "fix(ui): preserve tray badge contrast at native icon sizes"
```
