# Rodaje Backup

Aplicación de escritorio para Windows que realiza respaldos incrementales, verificables y reanudables de discos de rodaje a un recurso SMB. Es genérica: no depende de la estructura de carpetas ni del tipo de archivos. No necesita instalar software en la NAS ni en la Raspberry Pi.

## Instalación en Windows

1. Extrae este ZIP en una carpeta normal (no lo ejecutes dentro del ZIP). Instala Python 3.12 o 3.13 de 64 bits desde python.org si no está instalado. La compilación requiere conexión a Internet para descargar las dependencias.
2. Abre PowerShell en la carpeta extraída y ejecuta:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

El script crea un entorno virtual local, instala PySide6 y PyInstaller, ejecuta las pruebas, construye el ejecutable de Windows e instala una copia por usuario en `%LOCALAPPDATA%\RodajeBackup\App`. Crea un acceso en Inicio y activa el arranque en bandeja al iniciar sesión (desactivable desde la aplicación). No solicita permisos de administrador. No contiene un EXE precompilado.

Para generar el ejecutable sin instalarlo:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

Puedes copiar **toda** la carpeta `dist\RodajeBackup` al segundo ordenador y abrir `RodajeBackup.exe` desde ella sin instalar Python allí. Déjala en una ubicación permanente y marca «Iniciar con Windows» en ese equipo. Alternativamente, instala el proyecto desde el ZIP en ambos equipos. El ejecutable no está firmado; Windows puede advertir sobre su procedencia.

## Configuración de La Espiral

- Conecta el disco original y la unidad de red `Z:`. Comprueba que se puede acceder a la NAS desde el explorador. No ejecutes como administrador: las unidades de red de Windows dependen de la sesión de usuario.
- Pulsa «Nuevo respaldo». Elige el disco, la carpeta `SAMPLE_PROJECT` y la carpeta base `Z:\`. La aplicación almacena la ruta UNC equivalente, `\\192.0.2.10\share`, para evitar depender de la letra Z.
- Se creará `Z:\SAMPLE_PROJECT_BACKUP`, con la estructura original. Se identifica el volumen por su número de serie de sistema de archivos y su ruta relativa. Un cambio de letra no invalida el perfil. Si se formatea el disco o cambia su identidad, no se reasocia automáticamente.
- En el segundo equipo, con la NAS accesible, pulsa «Abrir respaldo NAS» y selecciona `Z:\SAMPLE_PROJECT_BACKUP` después de que el primer equipo haya inicializado el respaldo. No necesitas conectar el disco original. También puedes exportar/importar el perfil JSON, o configurarlo con el mismo disco físicamente conectado. No hay contraseñas en los perfiles.
- La aplicación funciona en segundo plano desde la bandeja, reintenta automáticamente cada cinco segundos y detecta el disco al conectarlo. Se ejecuta tras iniciar sesión en Windows, no como servicio antes del inicio de sesión. El botón Pausar se aplica al equipo local; no detiene otros ordenadores.
- No es necesario usar un servidor intermediario. Si tienes Tailscale y la ruta autorizada, el mismo recurso SMB es accesible en remoto. Una caída de red conserva los parciales recuperables; una reanudación a través de WAN puede tardar debido a la comprobación de los bloques ya escritos.

## Monitor compartido, incluso sin disco

La NAS contiene un directorio de control reservado dentro de cada respaldo:

```
SAMPLE_PROJECT_BACKUP/
  VIDEO/...
  SONIDO/...
  MAKING_OF/...
  .rodaje-backup/
    project.json         identidad del volumen y carpeta
    lock                 exclusión mutua de escritores SMB
    status.json          inventario del último escaneo, progreso, equipo y actividad
    records/             manifiesto SHA-256 por ruta verificada
    partials/            archivos incompletos, fuera de la carpeta final
    conflicts/           nuevas versiones que no deben sobrescribir originales
```

No borres ni edites los metadatos. `status.json` se publica mediante reemplazo de un archivo temporal y se actualiza aproximadamente cada ocho segundos durante transferencias, y al terminar cada ciclo. Los monitores consultan la NAS cada cinco segundos. Una actualización reciente se considera evidencia de actividad, no una prueba infalible de que el proceso siga vivo; pasados 45 segundos se muestra como último estado registrado. Los relojes de ambos equipos deben estar sincronizados. Tras una caída, puede haber un pequeño desfase entre el estado global y los manifiestos individuales. Estos últimos se escriben cuando la copia ha pasado la verificación y se recargan cuando un escritor retoma el proyecto.

La pestaña «Inventario NAS» muestra las rutas con registro de verificación, tamaño, fecha, equipo, destino y SHA-256, incluso si se eliminó una ruta del origen. Cada ruta conserva el registro de su última versión verificada; los conflictos anteriores permanecen físicamente en la NAS. Se puede buscar en todo el inventario; la tabla limita la visualización a 1.000 coincidencias por rendimiento. El porcentaje global se refiere al último inventario del **origen** y los bytes verificados de ese inventario, no al espacio total de la NAS. Sin el disco conectado a ningún equipo no se pueden conocer archivos nuevos aún no escaneados. La lista es un historial de verificación, no una garantía de que nadie haya modificado los archivos después.

## Garantías y límites

- El motor no borra, renombra, mueve ni escribe el origen; tampoco elimina material del destino cuando desaparece del origen. Omite enlaces y puntos de reanálisis.
- Espera a que el tamaño y fecha de modificación sean estables (30 s por defecto, configurable) y abre el archivo de origen en Windows con un handle que impide accesos de escritura o borrado incompatibles mientras lo lee. Un escritor activo impide el respaldo. **No se puede inferir que un archivo cerrado está completo si el programa de volcado lo dejó truncado o cierra el archivo entre escrituras.** Para la garantía más fuerte, vuelca a una carpeta fuera de la raíz respaldada en el mismo disco y mueve/renombra el archivo terminado a su ruta final. Si usas herramientas DIT con verificación, conserva sus informes.
- Los parciales se comparan byte a byte con el origen antes de continuar. Se hace SHA-256 del contenido y se relee el archivo en la NAS antes de publicarlo mediante renombrado sin sobrescritura. Esto aumenta el tráfico de red, especialmente en remoto, pero protege el material. Un archivo final ya existente se compara antes de adoptarlo; si difiere, se conserva y se guarda una copia de conflicto separada.
- Las siguientes ejecuciones omiten las copias registradas si coinciden tamaño y mtime de origen/destino. Esto evita releer terabytes cada ciclo. Usa «Verificar todo» para volver a calcular hashes y detectar modificaciones con metadatos idénticos o corrupción posterior. No edites las copias en la NAS con otras aplicaciones.
- La exclusión mutua usa un handle exclusivo SMB (no un archivo PID borrable). Es imprescindible verificar que el servidor Samba antiguo de esta NAS respeta esta semántica entre clientes. El motor conserva el parcial y no publica archivos incompletos ante interrupciones normales. No puede garantizarse durabilidad física frente a fallos de discos, cortes de corriente, errores del servidor o manipulación externa. La aplicación no sustituye una tercera copia independiente. La EX2 actual usa JBOD sin redundancia; no borres las tarjetas/disco original solo porque el programa muestre 100 %.
- La NAS es la fuente de verdad; no se instala SQLite compartido en SMB. No se toca el agente Advent of Code ni su configuración de red. Si hay una limitación QoS remota, la transferencia puede ralentizarse; si falla, la aplicación la vuelve a intentar.
- La aplicación usa PySide6/Qt Widgets nativo, no QML; la interfaz es un escritorio operativo, no una imagen o prototipo. Para nombres/rutas especialmente largos, valida que Windows y la NAS aceptan las rutas antes de hacer el volcado.

## Pruebas obligatorias con los dos equipos

Haz las pruebas con datos sintéticos, no con la única copia del rodaje. Crea `TEST_PROJECT` en el disco y respáldala hacia una carpeta separada. No uses `SAMPLE_PROJECT` todavía.

Desde el proyecto fuente, tras construir:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe tools\smb_probe.py hold Z:\ --seconds 60
```

Mientras el primer equipo mantiene el bloqueo, ejecuta en el otro (con Python y el proyecto):

```powershell
.\.venv\Scripts\python.exe tools\smb_probe.py try Z:\
```

Debe indicar `OCUPADO`. Tras los 60 s debe indicar `LIBRE`. Comprueba la publicación no destructiva:

```powershell
.\.venv\Scripts\python.exe tools\smb_probe.py publish Z:\
```

La carpeta `Z:\.rodaje-backup-smb-probe` contiene exclusivamente archivos de prueba. Puedes eliminarla manualmente tras la comprobación.

Después valida en la aplicación:

1. Copia un archivo de prueba grande al disco y comprueba que no se respalda durante su escritura.
2. Interrumpe una copia de respaldo en curso (pausa o cierre). Debe quedar un parcial, nunca un archivo final incompleto.
3. Conecta el disco al otro ordenador y confirma reanudación y verificación; abre la app en el primer equipo sin disco y revisa el progreso compartido.
4. Desconecta temporalmente la red y vuelve a conectarla; comprueba que se reintenta. Simula también un cierre brusco solo con datos de prueba.
5. Comprueba el SHA-256 de origen/destino, por ejemplo `Get-FileHash -Algorithm SHA256 <ruta>`.
6. Modifica un archivo de prueba ya respaldado y comprueba que la versión anterior queda intacta y la nueva figura como conflicto respaldado.
7. Borra un archivo de prueba del origen; confirma que sigue en NAS y en el inventario de verificación.
8. Reinicia Windows y comprueba arranque en bandeja, detección del disco y acceso a la NAS; si usas Tailscale, prueba además desde otra red.

No des por válida la protección del rodaje hasta superar estas pruebas. La entrega ha ejecutado las pruebas de motor en Linux (emulación mediante sistema de archivos local y locks POSIX), no en Windows ni sobre tu NAS. Las pruebas de Windows se ejecutan al compilar; la interfaz Qt y el ejecutable requieren validación real en Windows.

## Desarrollo

`rodaje_backup/engine.py`: motor independiente de interfaz; `platform_io.py`: APIs Windows / lock POSIX para pruebas; `config.py`: perfiles y escrituras atómicas; `ui.py`: aplicación Qt; `tests/`: pruebas automáticas; `tools/smb_probe.py`: comprobación manual SMB.

El registro local está en `%LOCALAPPDATA%\RodajeBackup\backup.log`. Los perfiles están en `settings.json`, en la misma ubicación. El usuario y contraseña de la NAS se gestionan mediante Windows. Para detener la ejecución automática, desmarca «Iniciar con Windows» y sal desde la bandeja. Quitar un perfil no borra ninguna copia del origen o de la NAS.
