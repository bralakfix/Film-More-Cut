# Compilación de FFmpeg de Film-More-Cut

Esta carpeta reúne **cómo se compiló** el FFmpeg que acompaña al instalador de Film-More-Cut: los scripts, la configuración y el registro de la compilación. Lo publicamos para cumplir la licencia de FFmpeg (GNU GPL v3).

| Dato | Valor |
|---|---|
| Compilación | `win64-editoria-8.1`, FFmpeg `n8.1.3-34-ga35157abb9` |
| Fuente de FFmpeg | https://github.com/FFmpeg/FFmpeg.git, commit `a35157abb96167fd7308edc92b55408d5bb084b0`, **sin parches** (`receta/parches-aplicados.diff` está vacío) |
| Fecha de compilación | 2026-11-08 (`receta/origen.txt`) |
| Binarios distribuidos | `ffmpeg.exe`, SHA-256 `4227b382237e62ee5a00d1941d90f847195b6ccee55e043a221e2ca75eb4ef4e`<br>`ffprobe.exe`, SHA-256 `f742b863d976c85cc1aba9c574b58bdb4507c4e15e6cbe994f6fcdc43a4f27e7` |
| Licencia de los binarios | GPL v3 (`LICENSE.txt`); llevan x264, x265 y rubberband enlazadas de forma estática |

## Dónde está la fuente completa
Esta carpeta **no contiene** ni la fuente de FFmpeg ni la de sus 36 bibliotecas: suman unos 640 MB, y algún paquete supera el límite de 100 MB por archivo de GitHub. Esa fuente completa es la «Fuente Correspondiente» que pide la GPL v3 (§6 d).

Se adjunta en cada Release de GitHub que publica el instalador. La primera, la 0.19.1:
- **Release:** https://github.com/bralakfix/Film-More-Cut/releases/tag/v0.19.1
- **Archivo:** `ffmpeg-n8.1.3-34-win64-editoria-8.1-fuente-completa.tar`
- **Tamaño:** 673 587 200 B
- **SHA-256:** `a7e5a713af00291ceb3ec6457bb49f29145832115cb255f9d49772aa524fe57a`

`SHA256SUMS-fuente-completa.txt` es la lista de huellas de ese archivo, incluidas las de cada biblioteca, y `enlaces.txt` da sus nombres cortos. Todo lo que hay en esta carpeta también está dentro de él, con el mismo contenido, **salvo un archivo**: `util/editoria-guard.sh` (ver «Avisos»).

## Contenido
| Ruta | Qué es |
|---|---|
| `scripts-btbn-editoria/` | Los 201 scripts de compilación usados. Hay un solo cambio, en un mensaje de error de `util/editoria-guard.sh` (ver «Avisos»). Son una copia modificada de [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds), commit `63ac3265b0789ea16c7b1f8351cd2ad195a28722`, con licencia **MIT** (`scripts-btbn-editoria/LICENSE`, «Copyright 2020-2021 BtbN»). La variante del editor está en `variants/win64-editoria.sh`. |
| `scripts-btbn-editoria/CAMBIOS-EDITOR-IA.md` | Lista de los cambios hechos sobre BtbN y su motivo. Se conserva tal como se usó (ver «Avisos»). |
| `receta/build-interno.sh` | Lo que se ejecutó dentro del contenedor: descarga del commit exacto, comprobaciones, `configure` y `make` |
| `receta/Dockerfile`, `receta/imagen.txt` | Definición y *digest* de la imagen de compilación |
| `receta/configuracion/` | `config.log`, `config.mak`, `config.h`, `config_components.h` y el entorno (`entorno.txt`) |
| `receta/origen.txt`, `receta/estado-git.txt`, `receta/parches-aplicados.diff` | Origen exacto de la fuente de FFmpeg; árbol limpio y sin parches |
| `receta/SHA256SUMS` | Huellas de la receta. Incluye la fuente de FFmpeg (`ffmpeg-n8.1.3-34-…tar.xz`), que está en el archivo de la Release y no aquí, y `scripts-btbn-editoria.tar.xz`, que aquí aparece descomprimido como `scripts-btbn-editoria/`. |
| `manifiestos/` | Huella SHA-256, permisos y carpetas de cada script de `scripts-btbn-editoria/` |
| `LICENSE.txt` | GPL v3, la licencia de los binarios de FFmpeg |

## Comprobar que los archivos no han cambiado
Desde esta carpeta, con `sha256sum` (Git Bash, WSL o Linux):

```bash
cd scripts-btbn-editoria && sha256sum -c ../manifiestos/manifiesto-btbn-2026-11-07-v4.sha256
```

```bash
cd receta && sha256sum -c SHA256SUMS
```

Con la primera orden deben coincidir 200 de los 201 scripts. El que falla es `util/editoria-guard.sh`, editado para esta publicación (ver «Avisos»). En `receta` solo deben fallar los dos `.tar.xz`, porque no están en esta carpeta como tales. `.gitattributes` evita que git cambie los finales de línea.

## Cómo se compiló
En WSL 2 (Ubuntu), con Docker y la copia de los scripts dentro del sistema de archivos de Ubuntu:

```bash
QUICKBUILD=1 ./makeimage.sh win64 editoria 8.1
```

```bash
./build.sh win64 editoria 8.1
```

Las etapas de compilación se ejecutan **sin red** (`RUN --network=none`): todas las fuentes salen de `.cache/downloads`, que es el contenido de `bibliotecas/` del archivo de la Release.

## Avisos
- **Estos scripts solo se ejecutan en el equipo en que se compiló.** `util/editoria-guard.sh` se niega a continuar si la copia de trabajo, el disco de WSL, el de Docker o el intercambio no están donde los dejó ese equipo. Lo hace para no escribir en el disco del sistema. Para recompilar en otra máquina hay que adaptar o quitar esa comprobación. No hemos probado la compilación fuera de ese equipo.
- **`util/editoria-guard.sh` lleva un cambio respecto a lo que se usó:** en la línea 20, el ejemplo de ruta de un mensaje de error pasa de `/home/<nombre de usuario real>/build/…` a `/home/<usuario>/build/…`, para no publicar el usuario del equipo. Solo cambia el texto del mensaje, no lo que hace el script.
  - **Huella publicada aquí:** SHA-256 `06f0b485796b3d32d8c4529b2373bca1e7d1a2e0deb6868f6fd198aed6e07819`.
  - **Huella de lo usado:** `9e39b7ed911bc95574325c31896b90390ebe62e4b29fd9799958590186a63d81`, la que figura en el manifiesto v4 y en el `.tar` de la Release `v0.19.1`, que sigue teniendo el texto original.
- **Al clonar en Windows,** git no conserva el permiso de ejecución. Los permisos originales están en `manifiestos/manifiesto-btbn-2026-11-07-v4.modos` (`build.sh`, `download.sh`, `makeimage.sh`… son `755`).
- **Los flujos `scripts-btbn-editoria/.github/workflows/` son de BtbN** y no se ejecutan desde una subcarpeta: GitHub solo lee los de la raíz.
- **`CAMBIOS-EDITOR-IA.md` refleja el trabajo de entonces y no está al día:**
  - sus primeras líneas dicen que la copia no se había usado aún (después se usó en esta compilación);
  - cita el nombre anterior del proyecto («Editor IA»);
  - remite a carpetas y documentos internos que no se publican (`btbn-original`, `propuesta/`, `parteB/`, `docs/auditoria-beta/`).

  No lo hemos editado para que coincida byte a byte con lo usado.
- **Esto no es una conclusión legal:** el cumplimiento completo de la licencia requiere una revisión especializada.
