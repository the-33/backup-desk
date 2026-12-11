Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!ifndef APP_VERSION
!define APP_VERSION "1.4.3"
!endif
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\BackupDesk"
Name "Backup Desk ${APP_VERSION}"
OutFile "..\BackupDesk-Setup-windows-x64.exe"
InstallDir "$LOCALAPPDATA\BackupDesk"
RequestExecutionLevel user
SetCompressor zlib
ShowInstDetails show
BrandingText "Backup Desk | GPL v3"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$LOCALAPPDATA\BackupDesk\App\BackupDesk.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Ejecutar Backup Desk"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "..\LICENSE"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Spanish"

!macro CheckRunning
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "check-running.ps1"
  check_again:
  ClearErrors
  ExecWait '"$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "$PLUGINSDIR\check-running.ps1"' $0
  IfErrors check_failed
  StrCmp $0 0 check_done
  StrCmp $0 10 0 check_failed
  IfSilent check_failed
  MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Backup Desk está abierto. Cierra la aplicación desde el icono de la bandeja (Salir), para conservar el progreso, y pulsa Reintentar." IDRETRY check_again
  check_failed:
  SetErrorLevel 1
  Abort
  check_done:
!macroend

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "Backup Desk requiere Windows de 64 bits." /SD IDOK
    SetErrorLevel 1
    Abort
  ${EndIf}
  !insertmacro CheckRunning
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "..\dist\BackupDesk\check-runtime.ps1"
  File "..\dist\BackupDesk\RUNTIME-REQUIREMENTS.json"
  ClearErrors
  ExecWait '"$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "$PLUGINSDIR\check-runtime.ps1"' $0
  IfErrors runtime_missing
  StrCmp $0 0 runtime_ready
  runtime_missing:
    IfSilent runtime_abort
    MessageBox MB_YESNO|MB_ICONEXCLAMATION "Falta Microsoft Visual C++ Redistributable x64 o necesita una actualización. Instálalo desde Microsoft y vuelve a ejecutar este instalador. ¿Abrir la página oficial?" IDNO runtime_abort
    ExecShell "open" "https://aka.ms/vc14/vc_redist.x64.exe"
  runtime_abort:
    SetErrorLevel 1
    Abort
  runtime_ready:
FunctionEnd

Section "Backup Desk"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "..\BackupDesk-windows-x64.zip"
  File "install-payload.ps1"
  ClearErrors
  ExecWait '"$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "$PLUGINSDIR\install-payload.ps1"' $0
  IfErrors failed
  StrCmp $0 0 installed
  StrCmp $0 10 busy
  StrCmp $0 20 archive_failed failed
  busy:
    StrCpy $1 "Backup Desk está abierto. Cierra la aplicación desde la bandeja y vuelve a instalar."
    Goto show_error
  archive_failed:
    StrCpy $1 "No se pudo extraer el paquete de instalación."
    Goto show_error
  failed:
    StrCpy $1 "No se pudo completar la instalación."
  show_error:
    IfSilent abort_install
    MessageBox MB_YESNO|MB_ICONSTOP "$1$\r$\n$\r$\n¿Abrir el registro del error?" IDNO abort_install
    ExecShell "open" "$TEMP\BackupDesk-setup.log"
  abort_install:
    SetErrorLevel 1
    Abort
  installed:
    ClearErrors
    WriteUninstaller "$LOCALAPPDATA\BackupDesk\Uninstall.exe"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "Backup Desk"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "Backup Desk contributors"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$LOCALAPPDATA\BackupDesk\App\BackupDesk.exe"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$LOCALAPPDATA\BackupDesk\App"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '$\"$LOCALAPPDATA\BackupDesk\Uninstall.exe$\"'
    WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '$\"$LOCALAPPDATA\BackupDesk\Uninstall.exe$\" /S'
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
    IfErrors registration_failed done
    registration_failed:
      MessageBox MB_OK|MB_ICONEXCLAMATION "La aplicación se ha instalado, pero no se pudo registrar el desinstalador." /SD IDOK
      SetErrorLevel 1
      Abort
    done:
    SetOutPath "$LOCALAPPDATA\BackupDesk\App"
SectionEnd

Function un.onInit
  !insertmacro CheckRunning
FunctionEnd

Section "Uninstall"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "uninstall-payload.ps1"
  ClearErrors
  ExecWait '"$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "$PLUGINSDIR\uninstall-payload.ps1"' $0
  IfErrors un_failed
  StrCmp $0 0 un_done
  un_failed:
    IfSilent un_abort
    MessageBox MB_YESNO|MB_ICONSTOP "No se pudo desinstalar Backup Desk. Comprueba que está cerrado. ¿Abrir el registro?" IDNO un_abort
    ExecShell "open" "$TEMP\BackupDesk-uninstall.log"
  un_abort:
    SetErrorLevel 1
    Abort
  un_done:
    DeleteRegKey HKCU "${UNINSTALL_KEY}"
    Delete "$LOCALAPPDATA\BackupDesk\Uninstall.exe"
    DetailPrint "Se conservan los perfiles, preferencias, historial y respaldos."
SectionEnd
