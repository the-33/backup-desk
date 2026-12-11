# Backup Desk 1.4.0 — Corrección de CI

Aplicar sobre BackupDesk-1.4.0-installer.zip. El único cambio funcional es resolver la ruta de Python mediante `sys.executable`, en vez de convertir todas las coincidencias de Get-Command en una cadena. El workflow verifica que sea una sola ruta existente. build.ps1 mantiene sus comprobaciones de Python 3.12 x64.

Extraer en C:\Projects\BackupDesk. Revisar `git diff -- .github/workflows/windows.yml`, añadir el workflow y este README, hacer commit y push a main. Validar CI antes de regenerar el borrador de v1.4.0. No reinstalar ni cerrar la aplicación. No volver a ejecutar el workflow del commit antiguo.

Validación local: YAML analizado y comparación estructural del workflow; no se ha ejecutado PowerShell ni GitHub Actions en este entorno.
