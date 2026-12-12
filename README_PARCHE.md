# Backup Desk 1.4.8 — corrección del ciclo de vida Qt

Parche acumulativo sobre 1.4.8 con `BackupDesk-1.4.8-test-fix.zip` ya aplicado. No cambia la versión ni sustituye ese correctivo de pruebas.

## Diagnóstico

En Windows, tres pruebas de ventana con perfil seleccionado finalizan sus aserciones correctamente pero Python devuelve `0xC0000005` durante la recolección de basura. El árbol de carpetas almacenaba el método vinculado `MainWindow.change_priority` como referencia fuerte, creando un ciclo ventana → árbol → método → ventana. El cambio usa `weakref.WeakMethod` para métodos Python vinculados, resuelve el método al emitir el cambio e ignora receptores ya eliminados o inválidos en Qt. Las funciones independientes conservan su semántica. El origen nativo exacto del fallo queda sujeto a validación Windows.

## Archivos

- `backup_desk/ui.py`: referencia débil del callback de prioridad y protección del receptor Qt.
- `tests/test_ui.py`: aserción del tipo de referencia en ventana real y nueva prueba de regresión de liberación del receptor y emisión del desplegable.
- `README_PARCHE.md`: instrucciones.

No cambia el motor, la persistencia de perfiles, la interfaz visual ni el protocolo de respaldo. No se suprimen pruebas ni códigos de salida.

## Validación

En el entorno Linux de preparación: compilación correcta; 175 pruebas superadas y un módulo omitido porque PySide6 no está instalado. Queda por comprobar el módulo gráfico y la finalización nativa de Windows. Se esperan 197 pruebas totales con código de salida 0.

Aplicar desde PowerShell:

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive -Path "$HOME\Downloads\OperaGX\BackupDesk-1.4.8-qt-lifetime-fix.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -X faulthandler -m pytest -q
$code = $LASTEXITCODE
Write-Host ("Pytest: {0} (0x{0:X8})" -f [int]$code)
if ($code -ne 0) { throw "Pytest ha fallado: $code" }
```

No publicar ni generar tag hasta validar Windows y CI.
