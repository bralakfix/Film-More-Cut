# Crear plugins

Un plugin es una carpeta con un `plugin.json` en `plugins/user/<id>/` (los incluidos están en `plugins/builtin/`). El editor los descubre al arrancar o al abrir la pestaña de plugins (Diagnóstico → Plugins). Para añadir un efecto, una transición o una plantilla de gráficos **no hace falta tocar el código del editor**.

El `id` tiene puntos (`miautor.effect.calido`) y **la carpeta debe llamarse igual**. Los manifiestos se validan contra `schemas/plugin-manifest.schema.json`; el estado de cada plugin (cargado, rechazado, falta una dependencia, requiere aprobación) y el motivo se ven en el panel.

## Efectos

```json
{
  "schema_version": 1,
  "id": "miautor.effect.calido",
  "name": "Cálido",
  "version": "1.0.0",
  "type": "effect",
  "core_api": { "min": "1.0", "max_exclusive": "2.0" },
  "permissions": [],
  "config_schema": {
    "type": "object",
    "properties": {
      "fuerza": { "type": "number", "title": "Fuerza", "minimum": 0, "maximum": 1, "default": 0.4 }
    }
  },
  "entry": {
    "kind": "declarative",
    "ffmpeg_filter": "colorbalance=rs={fuerza}:rm={fuerza}",
    "preview_shader": "calido.glsl",
    "preview": "approximate"
  }
}
```

- `ffmpeg_filter` es una cadena de filtros con huecos `{parametro}`. Solo admite filtros de una **lista cerrada** (`engine/src/vedit_engine/plugins/templates.py`): blur, unsharp, hue, eq, colorbalance, colorchannelmixer, curves, chromakey, colorkey, pixelize, hflip/vflip, negate, noise, lutrgb/lutyuv, geq, scale, crop, pad, format, fade, vignette, rotate… Cualquier otro (`movie`, `subtitles`, `drawtext`, `sendcmd`, `frei0r`…) hace que el plugin se rechace. Sin `;`, sin etiquetas `[ ]`, máximo 8 filtros.
- Los parámetros (`config_schema.properties`) son de un tipo simple y **siempre con valor por defecto**: números (`minimum` y `maximum` obligatorios), booleanos, listas de opciones (`enum`), colores (`"format": "color"`, se sustituye como `0xRRGGBB`) y rutas elegidas por el usuario (`"format": "path"`, exigen permiso de lectura). La interfaz genera el formulario a partir de este esquema.
- `"alpha": true` si la salida lleva transparencia (como la pantalla verde): el clip deja ver las capas de abajo y no admite transiciones.
- `preview_shader` es un fragmento GLSL ES 3.0 con una sola función, `vec4 effect(vec2 uv)`. El editor declara por ti `u_src`, `u_size` (tamaño del cuadro en píxeles) y un uniforme por parámetro (`u_fuerza`; los colores son `vec3`) y te da `src(uv)` para leer la imagen. `uv` va de (0,0) arriba a la izquierda a (1,1). **`preview` declara la fidelidad respecto al filtro de FFmpeg**: `exact` o `approximate`; la interfaz avisa de las aproximaciones y la exportación siempre usa el filtro real.
- Si el filtro trabaja en RGB (por ejemplo `colorchannelmixer`), conviértelo desde y hacia YUV con la matriz BT.709 como hacen los efectos incluidos (`format=gbrp,…,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p`); si no, los colores se desplazan.

## Transiciones

```json
{
  "type": "transition",
  "entry": {
    "kind": "declarative",
    "ffmpeg_filter": "xfade=transition=wipeleft:duration={duration}",
    "preview_shader": "wipeleft.glsl",
    "preview": "exact"
  }
}
```

Debe ser exactamente **un filtro `xfade`**. `{duration}` lo pone el núcleo (y `offset=0` si no lo escribes). `xfade=transition=custom:expr='…'` permite definir la mezcla con una expresión por píxel (más lenta: unos 0,5 s por fotograma a 1080p). El shader define `vec4 transition(vec2 uv)` y dispone de `A(uv)` y `B(uv)` (el clip que sale y el que entra, ya ajustados al lienzo), `u_progress` (0 → 1) y `u_size`.

## Plantillas de gráficos

`type: "graphics_template"` con `"entry": { "kind": "declarative", "scene": "scene.json" }`. El `scene.json` es una escena (ver `schemas/scene.schema.json` y `engine/src/vedit_engine/graphics/scene.py` para el sistema de coordenadas) con huecos:

| Hueco | Significado |
|---|---|
| `{"$param": "color"}` | valor del parámetro (o las variables `aspect` y `duration`, en segundos) |
| `{"$sec": 0.4}` | un instante a 0,4 s del inicio del clip (admite `$param` dentro) |
| `{"$end": -0.35}` | un instante 0,35 s ANTES del final |
| `{"$add": […]}`, `{"$mul": […]}` | suma o producto de números y parámetros |
| `"Hola {nombre}"` | en un texto, `{nombre}` se sustituye por el parámetro; `{value}` se deja para los contadores |

Los parámetros de texto libre (`"format": "text"`, con `maxLength`) solo se admiten aquí, nunca en efectos ni transiciones. Si la duración del clip es corta, los keyframes se recortan a ella. El editor comprueba al cargar que la plantilla produce una escena válida con sus valores por defecto.

## Permisos

| Permiso | Qué permite |
|---|---|
| `fs.read:project` / `fs.read:media` | leer el proyecto o los medios (en declarativos: usar filtros que leen archivos, como `lut3d`; en código: recibir el proyecto) |
| `fs.write:cache` / `fs.write:temp` | escribir en una carpeta temporal del plugin |
| `fs.write:exports`, `gpu`, `network` | solo plugins con código (un declarativo que los pida se rechaza) |

Un plugin que usa algo que no declaró (`lut3d` sin permiso de lectura, `movie`, un permiso que su tipo no admite) **se rechaza** y el panel muestra el motivo.

## Plugins con código (herramientas de IA, exportadores)

`"entry": { "kind": "python", "module": "mimodulo", "timeout_s": 30, "max_memory_mb": 512 }` y un archivo `mimodulo.py` con `def run(payload: dict, ctx: dict) -> dict`. `ctx` trae `permissions`, `project` (solo con `fs.read:project`) y `cache_dir` (solo con `fs.write:cache`). Se ejecutan **solo tras tu aprobación** en el panel (la aprobación se pierde si cambia cualquier archivo del plugin), en un subproceso aparte con límites de tiempo y memoria, sin poder lanzar otros procesos y con la red bloqueada si no declaran `network`.

Límite honesto: Windows no ofrece un sandbox real para Python sin herramientas adicionales. Esto es aislamiento de procesos y aprobación, no una barrera de seguridad absoluta: aprueba solo código en el que confíes.
