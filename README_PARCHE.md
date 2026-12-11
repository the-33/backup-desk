# Backup Desk 1.4.4 — requisitos automáticos de Windows

Parche incremental sobre 1.4.3, aplicar en la raíz del proyecto. No modifica motor de respaldo, perfiles, inventario NAS ni checkpoints. El ejecutable de entrada sigue siendo `BackupDesk.exe`; el ejecutable PyInstaller pasa a `BackupDesk-core.exe`. El lanzador C# usa .NET Framework del propio Windows (no Visual C++). No se distribuye el runtime de Microsoft.

## Aplicar y validar

```powershell
Set-Location C:\Projects\BackupDesk
$zip = "$HOME\Downloads\OperaGX\BackupDesk-1.4.4.zip"
Expand-Archive -Path $zip -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git add -A
git diff --cached --stat
git commit -m "build: provision Windows runtime automatically and bridge legacy updates"
git push origin main
gh run watch --exit-status
```

Tras CI correcto:

```powershell
git tag -a v1.4.4 -m "Backup Desk 1.4.4 - Automatic runtime provisioning"
git push origin v1.4.4
gh run watch --exit-status
$dest = "$HOME\Downloads\OperaGX\BackupDesk-v1.4.4"
gh release download v1.4.4 --dir $dest
.\.venv\Scripts\python.exe tools/verify_release.py "$dest\BackupDesk-windows-x64.zip"
foreach ($name in @('BackupDesk-Setup-windows-x64.exe','BackupDesk-windows-x64.zip')) {
    $file = Join-Path $dest $name
    $expected = ((Get-Content "$file.sha256" -Raw).Trim() -split '\s+')[0]
    if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $expected) { throw "SHA256 incorrecto: $name" }
    Write-Host "$name`: SHA256 correcto"
}
```

## Comportamiento y límites de la transición

- Instalador gráfico: después de aceptar la instalación, comprueba los DLL del sistema. Si faltan, descarga desde `https://aka.ms/vc14/vc_redist.x64.exe`, verifica firma Authenticode y editor Microsoft Corporation, solicita UAC para instalar `/install /passive /norestart` y revalida versiones. Si no está listo, no reemplaza App. El runtime es un requisito del sistema y no se desinstala con Backup Desk.
- Actualizador 1.4.4+: prepara el requisito antes de drenar la copia actual, con enfriamiento de 24 horas tras fallo/cancelación para evitar solicitudes repetidas. El instalador explícito no tiene ese enfriamiento.
- Actualizadores 1.4.0–1.4.2: no se pueden cambiar retroactivamente. Si falta el runtime, el lanzador inicia el script de provisión desde una carpeta local independiente de App, pausa las actualizaciones y devuelve un código de fallo rápidamente. El helper antiguo debe restaurar App dentro de su ventana de 5 s. Al completarse la provisión, se restaura la preferencia de actualización si no se ha modificado y el próximo sondeo puede reintentar. Si falla/cancela o necesita reiniciar, se deja pausada para evitar bucles, se muestra un aviso y se puede reintentar con el instalador (sin descarga manual del runtime). Si el runtime ya existe, arranca el core directamente.
- Registros: `%LOCALAPPDATA%\BackupDesk\runtime-install.log`, `runtime-launcher.log` y `update.log`.
- La prueba de CI de reversión usa el helper 1.4.2 original, un requisito imposible y un script de provisión simulado. No instala ni elimina runtimes del runner. No sustituye una prueba real de Windows sin el runtime; la ventana de 5 s del helper antiguo no se puede ampliar retroactivamente.

## Publicación

Conservar 1.4.2 en el primer equipo y 1.4.1 en el segundo. No reinstalar manualmente para las pruebas de autoactualización. Mantener el borrador hasta superar CI, auditoría y revisión de fuentes correspondiente a Qt/PySide y restantes componentes. La validación no constituye certificación jurídica. Una vez cerrada la revisión y publicable, probar ambas rutas automáticas, incluyendo una máquina virtual Windows desechable sin runtime para probar UAC, cancelación, reinicio requerido y preservación de la versión anterior; no desinstalar el runtime del ordenador real para simular el caso. No publicar los borradores antiguos.
