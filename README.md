# Backup Desk · 1.3.4

Aplicación de escritorio para Windows que realiza respaldos incrementales, verificables y reanudables de carpetas y discos a un recurso SMB. Es genérica: no depende de la estructura de carpetas ni del tipo de archivos. No necesita instalar software en la NAS ni en la Raspberry Pi.

## Instalación en Windows

1. Extrae este ZIP en una carpeta normal (no lo ejecutes dentro del ZIP). Instala Python 3.12 o 3.13 de 64 bits desde python.org si no está instalado. La compilación requiere conexión a Internet para descargar las dependencias.
2. Abre PowerShell en la carpeta extraída y ejecuta:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

El script crea un entorno virtual local, instala PySide6 y PyInstaller, ejecuta las pruebas, construye el ejecutable de Windows e instala una copia por usuario en `%LOCALAPPDATA%\RodajeBackup\App`. Crea un acceso «Backup Desk» en Inicio y activa el arranque en bandeja al iniciar sesión (desactivable desde la aplicación). No solicita permisos de administrador. No contiene un EXE precompilado.

Para generar el ejecutable sin instalarlo:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

En el segundo ordenador puedes instalar el paquete binario de una release sin Python: extrae `RodajeBackup-windows-x64.zip` y ejecuta `powershell -NoProfile -ExecutionPolicy Bypass -File .\install-release.ps1`. También puedes copiar toda la carpeta `dist\RodajeBackup` y ejecutar ese mismo instalador. La ejecución portátil funciona, pero la actualización automática requiere la instalación por usuario en `App`. El ejecutable, la carpeta de instalación, el nombre del módulo y los assets de release conservan el identificador interno RodajeBackup por compatibilidad con los actualizadores y perfiles de 1.1.0. El ejecutable no está firmado; Windows puede advertir sobre su procedencia.

## Configuración de La Espiral

- Conecta el disco original y la unidad de red `Z:`. Comprueba que se puede acceder a la NAS desde el explorador. No ejecutes como administrador: las unidades de red de Windows dependen de la sesión de usuario.
- Pulsa «Nuevo respaldo». Elige el disco, la carpeta `SAMPLE_PROJECT` y la carpeta base `Z:\`. La aplicación almacena la ruta UNC equivalente, `\\192.0.2.10\share`, para evitar depender de la letra Z.
- Se creará `Z:\SAMPLE_PROJECT_BACKUP`, con la estructura original. Se identifica el volumen por su número de serie de sistema de archivos y su ruta relativa. Un cambio de letra no invalida el perfil. Cuando el hardware expone un número de serie fiable, se registra además su huella SHA-256 en el perfil y `disk.json` de la NAS. Si cambia la identidad registrada o desaparece el número físico requerido, no se reasocia automáticamente. Los perfiles anteriores siguen funcionando con el ID de volumen: edita el perfil con el disco auténtico conectado para registrar la huella física si está disponible. Si el dispositivo USB no la proporciona, se conserva la identificación por volumen; las colisiones simultáneas se rechazan. No se escribe ninguna marca en el disco original.
- En el segundo equipo, con la NAS accesible, pulsa «Abrir respaldo NAS» y selecciona `Z:\SAMPLE_PROJECT_BACKUP` después de que el primer equipo haya inicializado el respaldo. No necesitas conectar el disco original. También puedes exportar/importar el perfil JSON, o configurarlo con el mismo disco físicamente conectado. No hay contraseñas en los perfiles.
- La aplicación funciona en segundo plano desde la bandeja, reintenta automáticamente en intervalos nominales de dos a cinco segundos y detecta el disco al conectarlo. Se ejecuta tras iniciar sesión en Windows, no como servicio antes del inicio de sesión. El botón Pausar se aplica al equipo local; no detiene otros ordenadores.
- No es necesario usar un servidor intermediario. Si tienes Tailscale y la ruta autorizada, el mismo recurso SMB es accesible en remoto. Una caída de red conserva los parciales recuperables; desde 1.3.0 los checkpoints reducen la relectura por WAN al último tramo registrado y el tramo pendiente de registrar, en condiciones normales. La verificación SHA-256 final sigue leyendo el temporal completo por SMB.

## Monitor compartido, incluso sin disco

La NAS contiene un directorio de control reservado dentro de cada respaldo:

```
SAMPLE_PROJECT_BACKUP/
  VIDEO/...
  SONIDO/...
  MAKING_OF/...
  .rodaje-backup/
    project.json         identidad del volumen y carpeta
    disk.json            huella física opcional del disco (1.1.0+)
    lock                 exclusión mutua de escritores SMB
    status.json          inventario del último escaneo, progreso, equipo y actividad
    records/             manifiesto SHA-256 por ruta verificada
    partials/            archivos incompletos, fuera de la carpeta final
    conflicts/           nuevas versiones que no deben sobrescribir originales
```

No borres ni edites los metadatos. `status.json` se publica mediante reemplazo de un archivo temporal y se actualiza aproximadamente cada dos segundos durante transferencias, y al terminar cada ciclo. Los monitores consultan la NAS aproximadamente cada dos segundos cuando el disco no está conectado; operaciones de red lentas pueden ampliar los intervalos. La interfaz actualiza sus métricas cada 100 ms y el motor publica progreso local como máximo cada 250 ms, con inventario completo como máximo cada segundo durante el progreso ordinario. Las tablas se actualizan cada segundo. Un escáner de solo lectura revisa el origen cada cinco segundos aproximadamente durante la transferencia: muestra material nuevo, pero la copia se sigue realizando secuencialmente y la validación definitiva se realiza antes de procesarlo. Desde 1.2.0, se distingue el equipo por un identificador local persistente (nombre de equipo para clientes antiguos). Solo se indica actividad remota reciente si el último estado corresponde a otro equipo, tiene menos de 45 segundos y el bloqueo SMB está ocupado. El estado registrado y el bloqueo no prueban por sí solos quién tiene el handle en ese instante. Si el bloqueo no está confirmado, el estado es histórico; si el bloqueo sigue ocupado por una sesión previa, se espera sin borrarlo ni forzar la toma de control. Los relojes de ambos equipos deben estar sincronizados. Tras una caída, puede haber un pequeño desfase entre el estado global y los manifiestos individuales. Estos últimos se escriben cuando la copia ha pasado la verificación y se recargan cuando un escritor retoma el proyecto.

La pestaña «Inventario NAS» muestra las rutas con registro de verificación, tamaño, fecha, equipo, destino y SHA-256, incluso si se eliminó una ruta del origen. Cada ruta conserva el registro de su última versión verificada; los conflictos anteriores permanecen físicamente en la NAS. Se puede buscar en todo el inventario; la tabla limita la visualización a 1.000 coincidencias por rendimiento. El porcentaje global se refiere al último inventario del **origen** y los bytes verificados de ese inventario, no al espacio total de la NAS. Sin el disco conectado a ningún equipo no se pueden conocer archivos nuevos aún no escaneados. La lista es un historial de verificación, no una garantía de que nadie haya modificado los archivos después.

## Garantías y límites

- El motor no borra, renombra, mueve ni escribe el origen; tampoco elimina material del destino cuando desaparece del origen. Omite enlaces y puntos de reanálisis.
- Espera a que el tamaño y fecha de modificación sean estables (30 s por defecto, configurable) y abre el archivo de origen en Windows con un handle que impide accesos de escritura o borrado incompatibles mientras lo lee. Un escritor activo impide el respaldo. **No se puede inferir que un archivo cerrado está completo si el programa de volcado lo dejó truncado o cierra el archivo entre escrituras.** Para la garantía más fuerte, vuelca a una carpeta fuera de la raíz respaldada en el mismo disco y mueve/renombra el archivo terminado a su ruta final. Si usas herramientas DIT con verificación, conserva sus informes.
- Desde 1.3.0, los archivos `.part` tienen un diario binario vecino `.checkpoints` en `partials/`: cabecera de versión, tamaño, mtime e intervalo de 64 MiB, seguida de SHA-256 de cada tramo del origen, en orden. Primero se confirma la escritura con `fsync` del parcial y después se escribe y confirma el checkpoint. Los hashes se consultan en lotes, sin una petición SMB por hash. Los diarios incompletos, antiguos o incompatibles se recuperan mediante comparación de los tramos sin registro. El origen se vuelve a leer localmente para reconstruir su SHA-256 completo y validar los hashes registrados; no se intenta combinar hashes de tramos para obtener el SHA-256 del archivo. En condiciones normales, si el parcial está incompleto solo se relee por SMB el último checkpoint y el tramo escrito que aún no tiene registro. Si el parcial está completo se pasa directamente a la verificación integral tras reconstruir el hash del origen. Un checkpoint no es prueba de integridad actual del archivo remoto.
- Antes de publicar, se lee independientemente el temporal completo por SMB y se verifica su SHA-256 global y por tramos. Si hay discrepancias se reescriben únicamente los tramos dañados de 64 MiB (o el último tramo más corto) y se repite la verificación integral. Si falla, no se publica. No se toca ningún archivo definitivo existente. El temporal se coloca en su ruta definitiva mediante una operación sin sobrescritura, y se elimina su diario si es posible. El contador global solo contabiliza archivos verificados. Un diario sobrante no valida un archivo ni autoriza la publicación. No manipules `.part`, `.checkpoints` ni otros metadatos. Un archivo final ya existente se compara antes de adoptarlo; si difiere, se conserva y se guarda una copia de conflicto separada.
- En «Editar perfil» puedes seleccionar el tamaño de lectura/escritura (automático: 4 MiB; opciones 1, 4, 8 y 16 MiB). El intervalo de checkpoint sigue fijo en 64 MiB para que dos ordenadores puedan reanudar el mismo archivo aunque usen tamaños de E/S diferentes. El valor automático mantiene el formato antiguo de los perfiles exportados; para volver a 1.2.0, utiliza el valor automático antes de guardar/exportar perfiles, o retira únicamente la clave opcional `transfer_block_mib` de la configuración local después de respaldarla. Recomendamos actualizar los dos equipos: versiones anteriores pueden recuperar los `.part` por comparación completa e ignoran los diarios, pero no entienden las fases nuevas ni la opción explícita de tamaño de bloque. La identidad del respaldo y los manifiestos SHA-256 existentes no cambian.
- Los indicadores distinguen lectura del origen local (`Comprobando checkpoints`), último tramo remoto, comparación de parciales sin checkpoint, escritura, reparación, verificación integral, publicación y registro. La barra animada aparece junto al texto y usa el acento de Windows con franjas de contraste; los puntos se animan cada 400 ms. La velocidad de copia y su gráfica muestran escritura; las velocidades de lectura aparecen en el detalle de la fase. Una animación indica espera/actividad, no certifica que una llamada SMB bloqueada esté avanzando.
- Las siguientes ejecuciones omiten las copias registradas si coinciden tamaño y mtime de origen/destino. Esto evita releer terabytes cada ciclo. Usa «Verificar todo» para volver a calcular hashes y detectar modificaciones con metadatos idénticos o corrupción posterior. No edites las copias en la NAS con otras aplicaciones.
- La exclusión mutua usa un handle exclusivo SMB (no un archivo PID borrable). Es imprescindible verificar que el servidor Samba antiguo de esta NAS respeta esta semántica entre clientes. El motor conserva el parcial y no publica archivos incompletos ante interrupciones normales. No puede garantizarse durabilidad física frente a fallos de discos, cortes de corriente, errores del servidor o manipulación externa. La aplicación no sustituye una tercera copia independiente. La EX2 actual usa JBOD sin redundancia; no borres las tarjetas/disco original solo porque el programa muestre 100 %.
- La NAS es la fuente de verdad; no se instala SQLite compartido en SMB. No se toca el agente Advent of Code ni su configuración de red. Si hay una limitación QoS remota, la transferencia puede ralentizarse; si falla, la aplicación la vuelve a intentar.
- La aplicación usa PySide6/Qt Widgets nativo, no QML. Desde 1.2.0 emplea el estilo clásico Fusion, paletas neutras claras y oscuras y el acento de Windows para selecciones y progreso (azul de reserva si no se puede leer). Usa el icono del propio ejecutable en ventana, bandeja y panel lateral; no se dibuja un segundo logotipo. Arrastra los separadores para redimensionar los paneles y los encabezados para ajustar o mover columnas. Se guarda la distribución en layout.ini. La gráfica de escritura muestra los últimos 60 s con escala MB/s; las velocidades de lectura durante verificación se presentan aparte. Una barra indeterminada señala operaciones en curso o esperas, no garantiza que una operación de red bloqueada esté avanzando. Para nombres/rutas especialmente largos, valida que Windows y la NAS aceptan las rutas antes de hacer el volcado.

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


## Versionado y releases

El número de versión vive en `rodaje_backup/__init__.py`. Los tags estables siguen SemVer (`v1.1.0`, `v1.1.1`, etc.). El workflow `.github/workflows/windows.yml` ejecuta pruebas y compila en Windows x64, y publica el ZIP binario y su SHA-256 al subir un tag. La release debe corresponder al número de versión del código. No subas perfiles, material audiovisual, credenciales ni contenido de la NAS a GitHub.

La primera vez crea un repositorio **público de código**, si lo autorizas, y configura su nombre `propietario/repositorio` en «Actualizaciones…» de cada equipo. Las releases públicas no necesitan almacenar tokens. Si quieres que el repositorio sea privado, esta implementación no descargará releases privadas: habrá que diseñar otro mecanismo de autenticación. El paquete compilado por GitHub lleva el repositorio configurado de origen, por lo que las instalaciones nuevas no requieren escribirlo manualmente. El actualizador consulta la última release estable al iniciar y cada 15 minutos. Verifica tamaño, digest SHA-256 de GitHub y estructura/versión del ZIP; no equivale a firma de código. Confía exclusivamente en un repositorio que controles.

Cuando una actualización está descargada, termina el archivo en curso (incluyendo la verificación), deja de iniciar archivos nuevos, espera a que se detengan los workers y reinicia. Conserva los perfiles, el inventario y los parciales. Si la operación de intercambio falla y no hay instancia activa, intenta recuperar el directorio anterior. `App-previous-*` conserva las versiones anteriores; `update.log` registra el resultado. Una operación de red bloqueada puede retrasar la actualización indefinidamente; no se fuerza el cierre. La comprobación de inicio detecta salidas inmediatas, no certifica que una versión que arranca esté libre de errores. Si es necesario, cierra la aplicación desde la bandeja y recupera manualmente una instalación anterior. No borres `settings.json`, `theme.json` ni `updates.json`.

### Validación específica de 1.2.0 (conservada)

- Con datos sintéticos, cambia la letra del mismo disco (Administración de discos de Windows) y verifica que se encuentra automáticamente. Pon otro disco en la letra antigua y comprueba que no inicia el respaldo de ese disco. No cambies letras ni desconectes el disco mientras se esté volcando el rodaje real.
- Registra la huella física desde Editar perfil con el disco original conectado y, si Windows la ofrece, comprueba la detección en ambos ordenadores. Algunos adaptadores USB ocultan o cambian el serial; si se registra uno y luego no coincide, el motor se queda esperando en vez de copiar un disco dudoso.
- Comprueba que un nuevo archivo aparece en el inventario durante una transferencia grande y se copia posteriormente cuando está estable. Prueba tema automático, claro y oscuro, progreso por roll y monitor sin disco.
- Publica `v1.2.0`, instala el binario en ambos equipos y publica luego `v1.2.1` con un cambio inocuo y `__version__` actualizado. Verifica que la actualización se descarga, espera a terminar el archivo, conserva perfiles y vuelve a arrancar. Prueba rechazo de un paquete corrupto y recuperación de una instalación previa con archivos de prueba.
- Comprueba que mover el puntero sobre filas, barras y desplegables no oculta texto. Cambia el acento de Windows y los temas. Arrastra los paneles y columnas, reinicia y verifica que sus tamaños se conservan.
- Durante «Verificando temporal NAS», comprueba que existe el .part en la NAS y todavía no el archivo final; interrumpe esta fase y verifica que se recupera sin volver a enviar los datos completos.
- Con la otra aplicación cerrada, un bloqueo o una instantánea del mismo equipo nunca deben aparecer como actividad remota confirmada. Prueba también el monitor con la otra máquina realmente copiando.
- 56 pruebas de motor, identificación, estados remotos y actualización pasaron en Linux. Las pruebas gráficas añadidas se omiten cuando PySide6 no está instalado; el constructor de Windows las ejecuta. No se ha ejecutado la interfaz Qt, PowerShell, Win32 ni el flujo de release en esta sesión; la prueba en Windows y los bloqueos SMB reales siguen siendo obligatorios antes de respaldar material irremplazable.

### Validación específica de 1.3.0

- Con el perfil ficticio de prueba, deja una copia grande a medias (por ejemplo, pausa desde la interfaz tras superar varios intervalos de 64 MiB). Comprueba que hay un `.part` y un `.checkpoints` en la carpeta de control; no los edites. Reanuda o reinicia Windows y observa «Comprobando checkpoints», «Comprobando último checkpoint NAS» y «Copiando». El archivo solo debe aparecer en su ruta final después de «Verificando temporal NAS».
- Repite después de interrumpir la fase de verificación. Si el parcial está completo, no debe necesitar escribirlo otra vez salvo que falle la comparación. Contrasta los hashes de origen y destino con `Get-FileHash -Algorithm SHA256`.
- Prueba los dos equipos con datos ficticios. El segundo debe recuperar el parcial a través del bloqueo SMB, aunque tenga otro tamaño de E/S. Los parciales anteriores sin diario se comparan íntegramente la primera vez y se registran checkpoints al progresar.
- La prueba instrumentada `test_checkpoint_resume_reduces_remote_reads` cuenta bytes reales leídos del temporal por el motor (sistema de archivos de prueba, no medición WAN). Con 13.312 B ya escritos y tramos simulados de 2.048 B, solo se leen 3.072 B del parcial antes de copiar el sufijo, y se realiza una relectura final íntegra. La prueba de corrupción comprueba que únicamente se reescribe el tramo afectado y se verifica otra vez el archivo completo. No se ha medido el caudal real de esta EX2.
- La verificación sigue realizándose desde el cliente, no mediante SSH en la NAS. No se habilita SSH ni se instala código en la NAS/Raspberry. Una verificación remota nativa es una optimización futura que requiere probar el firmware y una autenticación segura.

### Validación específica de 1.3.1

- El estado ocupa una línea sin saltos; los puntos se animan cada 400 ms sin variar el ancho asignado. La barra queda debajo del subtexto y su espacio se reserva también cuando está oculta. Si el panel se estrecha tanto que el estado se recorta, el tooltip conserva el texto completo.
- Las franjas utilizan el acento de Windows mezclado con el fondo neutro y una diferencia tonal moderada. Comprueba los temas claro y oscuro, los tres fotogramas de puntos y el estado «Al día». Arrastra los separadores para probar el comportamiento con poco espacio.
- No se cambia el motor de respaldo, los checkpoints ni los formatos de configuración.


### Novedades y validación de 1.3.2

- Cambio de tema en caliente: se usan fuentes Qt para el énfasis, sin hojas de estilo individuales que retengan el color anterior. La paleta global y las paletas heredadas se actualizan en los widgets existentes. Comprueba los títulos, estadísticas, pie, tabla, gráfico, desplegables y menú de bandeja tras alternar claro/oscuro varias veces durante una copia.
- Piloto NAS: verde cuando el respaldo está accesible, ámbar mientras se comprueba, rojo si no hay acceso o hay conflicto de credenciales, gris cuando no se ha comprobado. El piloto representa la disponibilidad, no el progreso.
- Indicador animado: base de acento de Windows al 92 % y diferencia tonal del 30 % para las franjas; conserva la geometría y puntos de la versión anterior. Los encabezados, etiquetas de rutas y fases destacan en negrita con separadores neutros.
- Bandeja: mismo icono base con piloto de actividad. Acento = operación activa, verde = al día, ámbar = espera, rojo = error/avisos, gris = pausa o estado sin confirmar. El hover nativo muestra un resumen limitado por Windows; el clic derecho muestra el perfil, estado, progreso verificado, velocidad, tiempo estimado y si existe actividad remota. La velocidad de verificación se distingue de la de escritura. Sin confirmación de actividad se muestra el último inventario, sin velocidad ni ETA ficticias.
- Si hay varios perfiles, se priorizan errores y después operaciones activas; en igualdad se prefiere el perfil seleccionado. El perfil mostrado queda fijado mientras el menú permanece abierto. El menú permite mostrar la ventana, pausar/reanudar localmente, abrir origen/destino, solicitar una auditoría, ver avisos y buscar/configurar actualizaciones. No se fuerza el desbloqueo SMB ni se interrumpe un worker para reintentar.
- El tiempo estimado global en bandeja durante copia corresponde solo a la escritura restante, no incluye relectura SHA-256 ni esperas. Durante verificación se muestra el tiempo de esa fase. La barra refleja únicamente material verificado.
- 80 pruebas no gráficas superadas en Linux, incluidas 11 nuevas pruebas de estados y resumen. PySide6 no estaba instalado; las pruebas Qt añadidas de cambio de tema, overlay y menú se ejecutan en el constructor Windows. No se ha compilado ni validado visualmente el ejecutable Windows. No se cambia el motor, los checkpoints, la configuración, los metadatos de NAS ni el actualizador.

### Novedades de 1.3.3

El piloto del icono de bandeja es más grande y tiene doble contorno para fondos claros y oscuros. Las notificaciones de finalización solo se muestran la primera vez que se completa un respaldo no vacío y cuando se completa material nuevo o de contenido distinto. Los escaneos sin cambios, las verificaciones sin cambios y el arranque en segundo plano son silenciosos. El historial local `notifications.json` en la carpeta de configuración existente registra rutas relativas y hashes ya notificados por perfil. No modifica la NAS ni relee el contenido para decidir si avisar. La primera finalización tras actualizar puede mostrar un único aviso de un respaldo existente para inicializar el historial. Cada ordenador conserva su propio historial.

Validación 1.3.3: 86 pruebas no gráficas superadas en Linux; pruebas Qt omitidas por falta de PySide6.

### Novedades de 1.3.4

Corrección del piloto de bandeja a resolución nativa: contornos sólidos, sin suavizado que elimine los píxeles de contraste. Se conserva la prueba Qt original y se añade cobertura geométrica independiente. Motor y notificaciones sin cambios.
