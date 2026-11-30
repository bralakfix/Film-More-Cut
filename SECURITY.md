# Política de seguridad

## Versiones con soporte

Solo la última versión publicada (0.19.1) recibe correcciones.

## Cómo informar de una vulnerabilidad

**No abras un *issue* público con los detalles.** Usa la opción privada de GitHub: pestaña **Security** › **Report a vulnerability**. Indica la versión, los pasos para reproducirlo y su impacto.

## Diseño de seguridad (resumen)

- **El servicio local escucha solo en `127.0.0.1`** y exige un token de sesión que genera la aplicación al arrancar.
- **Los plugins declarativos** (efectos, transiciones, plantillas) no ejecutan código. **Los plugins con código** necesitan la aprobación expresa del usuario y se ejecutan aislados en un *Job Object* de Windows. No es un aislamiento absoluto.
- **No hay telemetría.** La red solo se usa para descargar los modelos que el usuario elige, y se comprueba su SHA-256.
- **El registro de fallos** quita tokens y contraseñas de su contexto antes de guardarlo.
- **El instalador no está firmado digitalmente.**
