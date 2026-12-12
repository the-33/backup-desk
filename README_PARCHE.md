# Backup Desk 1.4.6 — corrección y diagnóstico del smoke test de Windows

Aplicar sobre 1.4.6 después del fallo `TimeoutExpired` de `tools/smoke_distribution.py`.
No se cambia la versión ni el motor, la UI, la telemetría o el actualizador.

## Diagnóstico

El log original confirma 177 pruebas Python correctas, PyInstaller y CLR compilados, auditoría Qt y comprobación del runtime correctas. El proceso de smoke test no sale en 60 segundos. No hay información suficiente para identificar la causa exacta. Una excepción no capturada del ejecutable windowed puede dejar un diálogo de error bloqueando el worker.

- La prueba Python registra las fases de importación, QApplication, TLS, HTTPS, icono, renderizado y event loop. Captura excepciones y excepciones de callbacks Qt; devuelve código no cero en caso de fallo. Un watchdog imprime la pila Python a los 40 segundos si la prueba sigue activa.
- El lanzador CLR registra su comprobación de runtime y el arranque/fin del proceso core durante el smoke test. La ejecución normal no genera esas trazas.
- El runner conserva el límite de 60 segundos, limpia únicamente el árbol de procesos que inició y muestra las dos trazas en CI tanto en éxito como en fallo. Exige código cero y marcador explícito de finalización. No omite TLS, HTTPS ni renderizado real.

## Aplicación

```powershell
Set-Location C:\Projects\BackupDesk
Expand-Archive "$HOME\Downloads\OperaGX\BackupDesk-1.4.6-smoke-fix.zip" -DestinationPath . -Force
.\.venv\Scripts\python.exe -m pytest -q
git add -A
git diff --cached --stat
git commit -m "fix(ci): make frozen smoke failures noninteractive and diagnosable"
git push origin main
gh run watch --exit-status
```

Validación local Linux: 169 correctas, 1 módulo Qt omitido. El lanzador C# y el ejecutable congelado con Qt Windows requieren CI. Si aún falla, conservar los bloques `--- smoke.log.launcher ---` y `--- smoke.log ---` del nuevo log: permiten localizar la última etapa alcanzada y la excepción o pila si está disponible. No generar el tag hasta pasar CI.
