# Backup Desk 1.4.5 — automatización de fuentes de release

Parche de infraestructura únicamente. No cambia la versión, el motor, la UI, el instalador ni el actualizador. Aplicar sobre main con el código de la 1.4.5 ya incorporado; no mover ni recrear el tag v1.4.5.

## Aplicar

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive "$HOME\Downloads\OperaGX\BackupDesk-1.4.5-source-ci.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git add -A
git diff --cached --stat
git commit -m "ci: attach verified Qt sources to draft releases"
git push origin main
```

## Completar la release existente

```powershell
gh workflow run attach-release-sources.yml --ref main -f tag=v1.4.5
gh run list --workflow attach-release-sources.yml --limit 5
gh run watch --exit-status
```

Seleccionar la ejecución **Attach Qt sources to existing draft** (no la compilación normal de main). Al terminar correctamente:

```powershell
gh release view v1.4.5
```

Deben existir los seis artefactos originales y los dos archivos fuente oficiales. La acción no publica la release. Tras revisar los resultados, `gh release edit v1.4.5 --draft=false --prerelease=false --latest`.

## Versiones futuras

Los builds por tag descargarán y verificarán ambos archivos antes de crear el borrador. Las fuentes permanecen fuera del ZIP/EXE de la aplicación. Los builds normales de main y PR no descargan los archivos de 441 MiB. Si cambia Qt/PySide/Shiboken, revisar y actualizar los pins oficiales en `tools/qt_release_sources.py`; no se aceptan versiones desconocidas ni hashes calculados a partir de una descarga no confiable.

El workflow manual comprueba el manifiesto frente al commit del tag, rechaza releases publicadas y no sobrescribe assets. Si se reejecuta, verifica los archivos ya presentes y solo sube los que faltan. Evitar publicar o editar el mismo borrador durante la ejecución.

Validación local: 154 tests correctos, 1 módulo gráfico omitido. Las pruebas nuevas simulan descargas/API y verifican rechazo de versiones/hash incorrectos, borradores publicados y reejecución. No se ha ejecutado la acción remota ni descargado los archivos reales en este entorno. La automatización de fuentes oficiales no certifica que se hayan recuperado todos los materiales de compilación específicos del wheel.
