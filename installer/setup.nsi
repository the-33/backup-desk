Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!ifndef APP_VERSION
!define APP_VERSION "1.4.0"
!endif
Name "Backup Desk ${APP_VERSION}"
OutFile "..\BackupDesk-Setup-windows-x64.exe"
RequestExecutionLevel user
SetCompressor zlib
ShowInstDetails show
BrandingText "Backup Desk | GPL v3"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "..\LICENSE"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_LANGUAGE "Spanish"
!insertmacro MUI_LANGUAGE "English"
Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "Backup Desk requires 64-bit Windows." /SD IDOK
    SetErrorLevel 1
    Abort
  ${EndIf}
FunctionEnd
Section "Backup Desk"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "..\BackupDesk-windows-x64.zip"
  File "install-payload.ps1"
  ClearErrors
  IfSilent silent interactive
  silent:
    ExecWait '"$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\install-payload.ps1" -Silent' $0
    Goto result
  interactive:
    ExecWait '"$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "$PLUGINSDIR\install-payload.ps1"' $0
  result:
  IfErrors failed
  StrCmp $0 0 done failed
  failed:
    MessageBox MB_OK|MB_ICONSTOP "Installation failed. Close Backup Desk from the tray and retry. See %TEMP%\BackupDesk-setup.log." /SD IDOK
    SetErrorLevel 1
    Abort
  done:
SectionEnd
