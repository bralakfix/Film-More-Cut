; Personalización del instalador NSIS (electron-builder). Comentarios en español; los macros son los de electron-builder.

; En una instalación nueva, la carpeta propuesta es D:\Film-More-Cut si existe esa unidad (el espacio de C: suele ser corto: el
; editor guarda ahí proyectos, caché y modelos). El usuario puede cambiarla en la pantalla de carpeta.
!macro customInit
  ReadRegStr $0 SHELL_CONTEXT "${INSTALL_REGISTRY_KEY}" InstallLocation
  ; Solo si no hay instalación previa y no se pasó /D=carpeta (en ese caso $INSTDIR ya no es la carpeta por defecto).
  ${If} $0 == ""
  ${AndIf} $INSTDIR == "$LOCALAPPDATA\Programs\${APP_FILENAME}"
    IfFileExists "D:\*.*" 0 +2
      StrCpy $INSTDIR "D:\Film-More-Cut"
  ${EndIf}

  ; electron-builder copia el instalador entero (1,3 GB) a %LOCALAPPDATA%\@veditdesktop-updater\installer.exe para las
  ; actualizaciones automáticas de electron-updater, que este editor no usa: la copia solo ocupaba espacio en C:.
  ; Se impide sin escribir nada grande: se quita esa carpeta si quedó de una instalación anterior y en su lugar se deja un
  ; ARCHIVO vacío con su nombre, así la carpeta no se puede crear y la copia falla (la macro `copyFile` ignora el error).
  ; `customInstall` borra ese archivo al terminar.
  ${StdUtils.GetParentPath} $R9 "$LOCALAPPDATA\${APP_INSTALLER_STORE_FILE}"
  RMDir /r "$R9"
  FileOpen $R8 "$R9" w
  FileClose $R8
!macroend

!macro customInstall
  ${StdUtils.GetParentPath} $R9 "$LOCALAPPDATA\${APP_INSTALLER_STORE_FILE}"
  Delete "$R9"
  RMDir /r "$R9"
!macroend

; Al desinstalar se quita el programa, pero NUNCA lo que has creado: proyectos, exportaciones, modelos descargados, memoria
; de estilo, copias de seguridad, caché y tus perfiles, estilos y plugins. Esas carpetas siguen en la carpeta de instalación.
!macro customRemoveFiles
  RMDir /r "$INSTDIR\resources"
  RMDir /r "$INSTDIR\locales"
  Delete "$INSTDIR\*.*"
  RMDir /r "$INSTDIR\vedit\runtime"
  RMDir /r "$INSTDIR\vedit\tools"
  RMDir /r "$INSTDIR\vedit\app"
  RMDir /r "$INSTDIR\vedit\schemas"
  RMDir /r "$INSTDIR\vedit\assets"
  RMDir /r "$INSTDIR\vedit\docs"
  RMDir /r "$INSTDIR\vedit\plugins\builtin"
  Delete "$INSTDIR\vedit\VERSION"
  ${IfNot} ${Silent}
    MessageBox MB_OK|MB_ICONINFORMATION "Se desinstaló el programa. Tus proyectos, modelos, exportaciones y ajustes siguen en:$\r$\n$INSTDIR\vedit$\r$\n$\r$\nBórralos a mano si ya no los necesitas."
  ${EndIf}
!macroend
