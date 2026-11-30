"""Genera los plugins incluidos de plugins/builtin (efectos, transiciones y plantillas de gráficos).

Los plugins resultantes son solo datos (plugin.json, shaders GLSL de vista previa y escenas JSON): el motor no tiene
ningún conocimiento de ellos. Este script existe para mantener juntos sus tres archivos y regenerarlos de forma
coherente; el resultado se versiona.

Uso:  .\\.venv\\Scripts\\python.exe scripts\\gen_builtin_plugins.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "plugins" / "builtin"
F = 705_600_000
CORE = {"min": "1.0", "max_exclusive": "2.0"}


def write(plugin_id: str, manifest: dict, files: dict[str, str]) -> None:
    folder = OUT / plugin_id
    folder.mkdir(parents=True, exist_ok=True)
    full = {"schema_version": 1, "id": plugin_id, **manifest, "core_api": CORE, "tests": []}
    full.setdefault("permissions", [])
    order = [
        "schema_version",
        "id",
        "name",
        "description",
        "version",
        "type",
        "core_api",
        "capabilities",
        "dependencies",
    ]
    ordered = {k: full[k] for k in order if k in full} | {k: v for k, v in full.items() if k not in order}
    (folder / "plugin.json").write_text(json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for name, text in files.items():
        (folder / name).write_text(text.strip("\n") + "\n", encoding="utf-8")


def num(title: str, lo: float, hi: float, default: float, integer: bool = False) -> dict:
    return {
        "type": "integer" if integer else "number",
        "title": title,
        "minimum": lo,
        "maximum": hi,
        "default": default,
    }


def color(title: str, default: str) -> dict:
    return {"type": "string", "format": "color", "title": title, "default": default}


def text(title: str, default: str, limit: int = 60) -> dict:
    return {"type": "string", "format": "text", "title": title, "maxLength": limit, "default": default}


def schema(**props: dict) -> dict:
    return {"type": "object", "properties": props}


# ---- Efectos ------------------------------------------------------------------------------------------------------

YUV_BACK = "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p"


def effect(
    name: str, title: str, description: str, template: str, shader: str, params: dict | None = None,
    alpha: bool = False, preview: str = "exact", deps: list[str] | None = None,
) -> None:  # fmt: skip
    write(
        f"builtin.effect.{name}",
        {
            "name": title,
            "description": description,
            "version": "1.0.0",
            "type": "effect",
            "capabilities": [f"effect.{name}"],
            "dependencies": [f"filter.{d}" for d in (deps or [])],
            "config_schema": params or {"type": "object", "properties": {}},
            "inputs": [{"name": "in", "kind": "video"}],
            "outputs": [{"name": "out", "kind": "video"}],
            "entry": {
                "kind": "declarative",
                "ffmpeg_filter": template,
                "preview_shader": f"{name}.glsl",
                "alpha": alpha,
                "preview": preview,
            },
        },
        {f"{name}.glsl": shader},
    )


effect(
    "grayscale", "Blanco y negro", "Quita el color conservando la luminosidad.",
    "hue=s=0",
    "vec4 effect(vec2 uv) { vec4 s = src(uv); float y = dot(s.rgb, vec3(0.2126, 0.7152, 0.0722)); return vec4(vec3(y), s.a); }",
    deps=["hue"],
)  # fmt: skip
effect(
    "saturation", "Saturación", "Intensifica o apaga los colores (0 = blanco y negro, 1 = original).",
    "hue=s={amount}",
    "vec4 effect(vec2 uv) { vec4 s = src(uv); float y = dot(s.rgb, vec3(0.2126, 0.7152, 0.0722));"
    " return vec4(clamp(mix(vec3(y), s.rgb, u_amount), 0.0, 1.0), s.a); }",
    schema(amount=num("Saturación", 0, 3, 1.5)),
    deps=["hue"],
)  # fmt: skip
effect(
    "sepia", "Sepia", "Tono cálido de fotografía antigua.",
    "format=gbrp,colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131:0," + YUV_BACK,
    "vec4 effect(vec2 uv) { vec4 s = src(uv); vec3 c = vec3(dot(s.rgb, vec3(.393, .769, .189)),"
    " dot(s.rgb, vec3(.349, .686, .168)), dot(s.rgb, vec3(.272, .534, .131))); return vec4(clamp(c, 0.0, 1.0), s.a); }",
    deps=["colorchannelmixer"],
)  # fmt: skip
effect(
    "negative", "Negativo", "Invierte los colores.",
    "format=gbrp,negate," + YUV_BACK,
    "vec4 effect(vec2 uv) { vec4 s = src(uv); return vec4(1.0 - s.rgb, s.a); }",
    deps=["negate"],
)  # fmt: skip
effect(
    "flip-horizontal", "Espejo horizontal", "Voltea la imagen de izquierda a derecha.",
    "hflip",
    "vec4 effect(vec2 uv) { return src(vec2(1.0 - uv.x, uv.y)); }",
    deps=["hflip"],
)  # fmt: skip
effect(
    "flip-vertical", "Espejo vertical", "Voltea la imagen de arriba abajo.",
    "vflip",
    "vec4 effect(vec2 uv) { return src(vec2(uv.x, 1.0 - uv.y)); }",
    deps=["vflip"],
)  # fmt: skip
effect(
    "blur", "Desenfoque", "Desenfoque gaussiano (sigma en píxeles del fotograma exportado).",
    "gblur=sigma={amount}",
    """
// Aproximación de la vista previa: 9x9 muestras con separación proporcional a sigma.
vec4 effect(vec2 uv) {
  float step_px = max(1.0, u_amount / 2.0);
  float sigma = max(0.0001, u_amount / step_px);
  vec4 acc = vec4(0.0);
  float wsum = 0.0;
  for (int j = -4; j <= 4; j++) {
    for (int i = -4; i <= 4; i++) {
      float w = exp(-float(i * i + j * j) / (2.0 * sigma * sigma));
      acc += w * src(uv + vec2(float(i), float(j)) * step_px / u_size);
      wsum += w;
    }
  }
  return acc / wsum;
}
""",
    schema(amount=num("Intensidad (sigma)", 0.5, 40, 6)),
    preview="approximate", deps=["gblur"],
)  # fmt: skip
effect(
    "sharpen", "Enfoque", "Realza los detalles (máscara de enfoque sobre la luminosidad).",
    "unsharp=5:5:{amount}:5:5:0",
    """
// Aproximación de la vista previa: máscara de enfoque con desenfoque de caja 5x5 sobre RGB.
vec4 effect(vec2 uv) {
  vec4 c = src(uv);
  vec3 blur = vec3(0.0);
  for (int j = -2; j <= 2; j++) for (int i = -2; i <= 2; i++) blur += src(uv + vec2(float(i), float(j)) / u_size).rgb;
  blur /= 25.0;
  return vec4(clamp(c.rgb + (c.rgb - blur) * u_amount, 0.0, 1.0), c.a);
}
""",
    schema(amount=num("Cantidad", 0, 2, 0.8)),
    preview="approximate", deps=["unsharp"],
)  # fmt: skip
effect(
    "pixelate", "Pixelado", "Convierte la imagen en bloques grandes.",
    "pixelize=w={block}:h={block}",
    """
// Aproximación de la vista previa: promedia 6x6 puntos del bloque (FFmpeg promedia todos).
vec4 effect(vec2 uv) {
  vec2 origin = floor(uv * u_size / u_block) * u_block;
  vec4 acc = vec4(0.0);
  for (int j = 0; j < 6; j++) for (int i = 0; i < 6; i++) acc += src((origin + (vec2(float(i), float(j)) + 0.5) / 6.0 * u_block) / u_size);
  return acc / 36.0;
}
""",
    schema(block=num("Tamaño del bloque (px)", 2, 200, 24, integer=True)),
    preview="approximate", deps=["pixelize"],
)  # fmt: skip
effect(
    "chroma-key", "Pantalla verde", "Hace transparente un color (pantalla verde o azul) para ver las capas de abajo.",
    "chromakey=color={key}:similarity={similarity}:blend={blend},format=yuva420p",
    """
// Distancia entre los colores en el plano de crominancia (BT.709, rango limitado), como el filtro de FFmpeg.
vec2 chroma(vec3 c) {
  float y = dot(c, vec3(0.2126, 0.7152, 0.0722));
  return 128.0 + 224.0 * vec2((c.b - y) / 1.8556, (c.r - y) / 1.5748);
}
vec4 effect(vec2 uv) {
  vec4 s = src(uv);
  float diff = length(chroma(s.rgb) - chroma(u_key)) / 255.0;
  float a = u_blend > 0.0001 ? clamp((diff - u_similarity) / u_blend, 0.0, 1.0) : (diff > u_similarity ? 1.0 : 0.0);
  return vec4(s.rgb, s.a * a);
}
""",
    schema(
        key=color("Color a quitar", "#00ff00"),
        similarity=num("Parecido", 0.01, 0.5, 0.15),
        blend=num("Suavizado del borde", 0, 0.5, 0.08),
    ),
    alpha=True, preview="approximate", deps=["chromakey"],
)  # fmt: skip


# ---- Transiciones -------------------------------------------------------------------------------------------------

PRELUDE_NOTE = "// Contrato: A(uv) y B(uv) leen los clips que salen y entran; u_progress va de 0 a 1; u_size es el tamaño en píxeles."


def transition(name: str, title: str, description: str, ffmpeg: str, shader: str, preview: str = "exact") -> None:
    write(
        f"builtin.transition.{name}",
        {
            "name": title,
            "description": description,
            "version": "1.0.0",
            "type": "transition",
            "capabilities": [f"transition.{name}"],
            "dependencies": ["filter.xfade"],
            "config_schema": {"type": "object", "properties": {}},
            "inputs": [{"name": "a", "kind": "video"}, {"name": "b", "kind": "video"}],
            "outputs": [{"name": "out", "kind": "video"}],
            "entry": {
                "kind": "declarative",
                "ffmpeg_filter": ffmpeg,
                "preview_shader": f"{name}.glsl",
                "preview": preview,
            },
        },
        {f"{name}.glsl": PRELUDE_NOTE + "\n" + shader},
    )


transition(
    "crossfade", "Fundido cruzado", "Un clip se disuelve en el siguiente.",
    "xfade=transition=fade:duration={duration}",
    "vec4 transition(vec2 uv) { return mix(A(uv), B(uv), u_progress); }",
)  # fmt: skip

# Las curvas de los fundidos a negro y a blanco de FFmpeg se miden (scripts/measure_fades.py) y se guardan como tablas
# de 21 puntos con los pesos de A, de B y de la constante; el shader las interpola.
FADE_TABLES = json.loads((Path(__file__).parent / "fade_tables.json").read_text(encoding="utf-8"))


def fade_shader(name: str) -> str:
    t = FADE_TABLES[name]
    arr = lambda key: ", ".join(f"{v:.4f}" for v in t[key])  # noqa: E731
    return f"""
// Curvas medidas de FFmpeg (21 puntos, progreso de 0 a 1): peso de A, peso de B y constante (0–1).
const float WA[21] = float[21]({arr("wa")});
const float WB[21] = float[21]({arr("wb")});
const float KK[21] = float[21]({arr("k")});
float tab(float t[21], float p) {{
  float x = clamp(p, 0.0, 1.0) * 20.0;
  int i = int(min(floor(x), 19.0));
  return mix(t[i], t[i + 1], x - float(i));
}}
vec4 transition(vec2 uv) {{
  float p = u_progress;
  return vec4(clamp(tab(WA, p) * A(uv).rgb + tab(WB, p) * B(uv).rgb + tab(KK, p), 0.0, 1.0), 1.0);
}}
"""


transition("fadeblack", "Fundido a negro", "Un clip se apaga a negro y el siguiente aparece desde el negro.",
           "xfade=transition=fadeblack:duration={duration}", fade_shader("fadeblack"), preview="approximate")  # fmt: skip
transition("fadewhite", "Fundido a blanco", "Un clip se enciende a blanco y el siguiente aparece desde el blanco.",
           "xfade=transition=fadewhite:duration={duration}", fade_shader("fadewhite"), preview="approximate")  # fmt: skip


def wipe(name: str, title: str, test: str, desc: str) -> None:
    transition(
        name, title, desc, f"xfade=transition={name}:duration={{duration}}",
        f"""
vec4 transition(vec2 uv) {{
  float W = u_size.x;
  float H = u_size.y;
  float x = floor(uv.x * W);
  float y = floor(uv.y * H);
  float zx = floor(W * u_progress);
  float zy = floor(H * u_progress);
  return ({test}) ? B(uv) : A(uv);
}}
""",
    )  # fmt: skip


wipe(
    "wipeleft", "Cortinilla a la izquierda", "x > W - zx", "El siguiente clip entra por la derecha como una cortinilla."
)
wipe("wiperight", "Cortinilla a la derecha", "x < zx", "El siguiente clip entra por la izquierda como una cortinilla.")
wipe("wipeup", "Cortinilla hacia arriba", "y > H - zy", "El siguiente clip entra por abajo como una cortinilla.")
wipe("wipedown", "Cortinilla hacia abajo", "y < zy", "El siguiente clip entra por arriba como una cortinilla.")

transition(
    "slideleft", "Deslizar a la izquierda", "El siguiente clip empuja al anterior hacia la izquierda.",
    "xfade=transition=slideleft:duration={duration}",
    """
vec4 transition(vec2 uv) {
  float W = u_size.x;
  float zx = floor(uv.x * W) + floor(W * u_progress);
  return zx < W ? A(vec2((zx + 0.5) / W, uv.y)) : B(vec2((zx - W + 0.5) / W, uv.y));
}
""",
)  # fmt: skip
transition(
    "slideright", "Deslizar a la derecha", "El siguiente clip empuja al anterior hacia la derecha.",
    "xfade=transition=slideright:duration={duration}",
    """
vec4 transition(vec2 uv) {
  float W = u_size.x;
  float zx = (W - 1.0) - floor(uv.x * W) + floor(W * u_progress);
  float src_x = zx < W ? (W - 1.0 - zx) : (W - 1.0 - (zx - W));
  vec2 p = vec2((src_x + 0.5) / W, uv.y);
  return zx < W ? A(p) : B(p);
}
""",
)  # fmt: skip
transition(
    "slideup", "Deslizar hacia arriba", "El siguiente clip empuja al anterior hacia arriba.",
    "xfade=transition=slideup:duration={duration}",
    """
vec4 transition(vec2 uv) {
  float H = u_size.y;
  float zy = floor(uv.y * H) + floor(H * u_progress);
  return zy < H ? A(vec2(uv.x, (zy + 0.5) / H)) : B(vec2(uv.x, (zy - H + 0.5) / H));
}
""",
)  # fmt: skip
transition(
    "slidedown", "Deslizar hacia abajo", "El siguiente clip empuja al anterior hacia abajo.",
    "xfade=transition=slidedown:duration={duration}",
    """
vec4 transition(vec2 uv) {
  float H = u_size.y;
  float zy = (H - 1.0) - floor(uv.y * H) + floor(H * u_progress);
  float src_y = zy < H ? (H - 1.0 - zy) : (H - 1.0 - (zy - H));
  vec2 p = vec2(uv.x, (src_y + 0.5) / H);
  return zy < H ? A(p) : B(p);
}
""",
)  # fmt: skip


# ---- Plantillas de gráficos ---------------------------------------------------------------------------------------


def sec(v: float | dict) -> dict:
    return {"$sec": v}


def end(v: float) -> dict:
    return {"$end": v}


def P(name: str) -> dict:
    return {"$param": name}


def K(*points: tuple) -> list[dict]:
    """Keyframes: (instante, valor[, suavización]); el instante es sec(...) o end(...)."""
    out = []
    for p in points:
        item = {"t": p[0], "v": p[1]}
        if len(p) > 2:
            item["ease"] = p[2]
        out.append(item)
    return out


FONTS = ["Montserrat", "Poppins", "Lato", "Open Sans", "Roboto", "Anton", "Bebas Neue", "Bangers"]


def font_param(default: str = "Montserrat") -> dict:
    return {"type": "string", "enum": FONTS, "title": "Fuente", "default": default}


def template(
    name: str, title: str, description: str, params: dict, scene_nodes: list, background: str | None = None
) -> None:
    scene: dict = {"schema_version": 1, "name": title, "nodes": scene_nodes}
    if background:
        scene["background"] = background
    write(
        f"builtin.graphics.{name}",
        {
            "name": title,
            "description": description,
            "version": "1.0.0",
            "type": "graphics_template",
            "capabilities": [f"graphics.{name}"],
            "config_schema": {"type": "object", "properties": params},
            "inputs": [],
            "outputs": [{"name": "out", "kind": "scene"}],
            "entry": {"kind": "declarative", "scene": "scene.json"},
        },
        {"scene.json": json.dumps(scene, indent=2, ensure_ascii=False)},
    )


FADE_OUT = (end(-0.35), 1), (end(0), 0)

template(
    "title", "Título", "Texto grande centrado con entrada suave y salida.",
    dict(
        text=text("Texto", "Título del video", 80), font=font_param(), color=color("Color", "#ffffff"),
        size=num("Tamaño", 0.04, 0.25, 0.1), y=num("Posición vertical", 0.05, 0.95, 0.5),
        shadow=color("Sombra", "#000000"),
    ),
    [
        {
            "id": "title", "type": "text", "text": P("text"), "font": P("font"), "style": "Bold", "color": P("color"),
            "size": P("size"), "x": 0.5, "y": P("y"), "align": "center", "max_width_frac": 0.86,
            "shadow": {"color": P("shadow"), "blur": 0.012, "dx": 0, "dy": 0.004},
            "keys": {
                "opacity": K((sec(0), 0), (sec(0.5), 1, "ease_out"), *FADE_OUT),
                "scale": K((sec(0), 0.94), (sec(0.5), 1, "ease_out_cubic")),
            },
        }
    ],
)  # fmt: skip

template(
    "lower-third", "Rótulo", "Nombre y descripción en la parte baja, con una barra de acento que entra deslizando.",
    dict(
        name=text("Nombre", "Nombre Apellido", 50), role=text("Descripción", "Cargo o descripción", 70),
        font=font_param(), accent=color("Color de acento", "#1a73e8"), panel=color("Fondo", "#101827"),
        text_color=color("Texto", "#ffffff"), y=num("Posición vertical", 0.5, 0.95, 0.84),
    ),
    [
        {
            "id": "group", "type": "group", "x": 0.06, "y": P("y"),
            "keys": {
                "x": K((sec(0), 0.02), (sec(0.55), 0.06, "ease_out_cubic")),
                "opacity": K((sec(0), 0), (sec(0.4), 1, "ease_out"), *FADE_OUT),
            },
            "children": [
                {"id": "panel", "type": "shape", "shape": "rect", "x": 0, "y": 0, "ax": 0, "width_frac": 0.36,
                 "height": 0.14, "radius": 0.01, "fill": P("panel")},
                {"id": "accent", "type": "shape", "shape": "rect", "x": 0, "y": 0, "ax": 0, "width": 0.01,
                 "height": 0.14, "fill": P("accent")},
                {"id": "name", "type": "text", "text": P("name"), "font": P("font"), "style": "Bold",
                 "color": P("text_color"), "size": 0.042, "x": 0.02, "y": -0.026, "ax": 0, "align": "left"},
                {"id": "role", "type": "text", "text": P("role"), "font": P("font"), "style": "Regular",
                 "color": P("text_color"), "size": 0.028, "x": 0.02, "y": 0.032, "ax": 0, "align": "left",
                 "opacity": 0.85},
            ],
        }
    ],
)  # fmt: skip

template(
    "arrow", "Flecha", "Flecha que se dibuja desde un punto hacia otro para señalar algo.",
    dict(
        color=color("Color", "#ff3b30"), x=num("Origen horizontal", 0, 1, 0.3), y=num("Origen vertical", 0, 1, 0.65),
        dx=num("Largo horizontal", -1.5, 1.5, 0.3), dy=num("Largo vertical", -1, 1, -0.2),
        thickness=num("Grosor", 0.003, 0.03, 0.01), head=num("Punta", 0.01, 0.15, 0.05),
    ),
    [
        {
            "id": "arrow", "type": "shape", "shape": "arrow", "x": P("x"), "y": P("y"), "dx": P("dx"), "dy": P("dy"),
            "head": P("head"), "stroke": {"color": P("color"), "width": P("thickness")},
            "keys": {
                "draw": K((sec(0), 0), (sec(0.55), 1, "ease_out_cubic")),
                "opacity": K((sec(0), 1), *FADE_OUT),
            },
        }
    ],
)  # fmt: skip

template(
    "line", "Línea", "Línea o subrayado que se traza de un extremo al otro.",
    dict(
        color=color("Color", "#ffd60a"), x=num("Inicio horizontal", 0, 1, 0.25), y=num("Inicio vertical", 0, 1, 0.6),
        dx=num("Largo horizontal", -1.8, 1.8, 0.5), dy=num("Largo vertical", -1, 1, 0),
        thickness=num("Grosor", 0.003, 0.05, 0.012),
    ),
    [
        {
            "id": "line", "type": "shape", "shape": "line", "x": P("x"), "y": P("y"), "dx": P("dx"), "dy": P("dy"),
            "stroke": {"color": P("color"), "width": P("thickness")},
            "keys": {"draw": K((sec(0), 0), (sec(0.5), 1, "ease_out_cubic")), "opacity": K((sec(0), 1), *FADE_OUT)},
        }
    ],
)  # fmt: skip

template(
    "circle", "Círculo de resalte", "Círculo que aparece con un pequeño rebote alrededor de algo.",
    dict(
        color=color("Color", "#ffd60a"), x=num("Posición horizontal", 0, 1, 0.5), y=num("Posición vertical", 0, 1, 0.5),
        size=num("Diámetro", 0.04, 1.2, 0.25), thickness=num("Grosor", 0.003, 0.05, 0.012),
    ),
    [
        {
            "id": "circle", "type": "shape", "shape": "ellipse", "x": P("x"), "y": P("y"), "width": P("size"),
            "height": P("size"), "stroke": {"color": P("color"), "width": P("thickness")},
            "keys": {
                "scale": K((sec(0), 0.5), (sec(0.45), 1, "ease_out_back")),
                "opacity": K((sec(0), 0), (sec(0.2), 1, "ease_out"), *FADE_OUT),
            },
        }
    ],
)  # fmt: skip

template(
    "box", "Recuadro", "Recuadro con esquinas redondeadas para destacar una zona de la imagen.",
    dict(
        color=color("Color", "#ff3b30"), x=num("Centro horizontal", 0, 1, 0.5), y=num("Centro vertical", 0, 1, 0.5),
        width=num("Ancho (fracción del cuadro)", 0.03, 1, 0.3), height=num("Alto (fracción del cuadro)", 0.03, 1, 0.3),
        thickness=num("Grosor", 0.003, 0.05, 0.008),
    ),
    [
        {
            "id": "box", "type": "shape", "shape": "rect", "x": P("x"), "y": P("y"), "width_frac": P("width"),
            "height_frac": P("height"), "radius": 0.012, "stroke": {"color": P("color"), "width": P("thickness")},
            "keys": {
                "scale": K((sec(0), 1.12), (sec(0.35), 1, "ease_out_cubic")),
                "opacity": K((sec(0), 0), (sec(0.25), 1, "ease_out"), *FADE_OUT),
            },
        }
    ],
)  # fmt: skip

template(
    "card", "Tarjeta", "Tarjeta con título y texto, para una definición o un dato.",
    dict(
        title=text("Título", "Título de la tarjeta", 50), body=text("Texto", "Aquí va una explicación breve.", 160),
        font=font_param(), panel=color("Fondo", "#101827"), accent=color("Acento", "#1a73e8"),
        text_color=color("Texto", "#ffffff"), x=num("Centro horizontal", 0.1, 0.9, 0.5),
        y=num("Centro vertical", 0.1, 0.9, 0.5),
    ),
    [
        {
            "id": "card", "type": "group", "x": P("x"), "y": P("y"),
            "keys": {
                "scale": K((sec(0), 0.92), (sec(0.45), 1, "ease_out_back")),
                "opacity": K((sec(0), 0), (sec(0.3), 1, "ease_out"), *FADE_OUT),
            },
            "children": [
                {"id": "panel", "type": "shape", "shape": "rect", "x": 0, "y": 0, "width_frac": 0.4, "height": 0.34,
                 "radius": 0.02, "fill": P("panel")},
                {"id": "bar", "type": "shape", "shape": "rect", "x": 0, "y": -0.15, "width_frac": 0.4, "height": 0.012,
                 "fill": P("accent")},
                {"id": "title", "type": "text", "text": P("title"), "font": P("font"), "style": "Bold",
                 "color": P("text_color"), "size": 0.045, "x": -0.17, "y": -0.075, "ax": 0, "align": "left",
                 "max_width_frac": 0.34},
                {"id": "body", "type": "text", "text": P("body"), "font": P("font"), "style": "Regular",
                 "color": P("text_color"), "size": 0.03, "x": -0.17, "y": 0.04, "ax": 0, "ay": 0.2, "align": "left",
                 "max_width_frac": 0.34, "opacity": 0.9},
            ],
        }
    ],
)  # fmt: skip

template(
    "counter", "Indicador numérico", "Cifra grande que cuenta hasta su valor, con una etiqueta debajo.",
    dict(
        number=num("Valor", -1000000, 1000000, 100), decimals=num("Decimales", 0, 3, 0, integer=True),
        prefix=text("Antes del número", "", 8), suffix=text("Después del número", "%", 8),
        label=text("Etiqueta", "Crecimiento", 60), font=font_param(), color=color("Color de la cifra", "#ffffff"),
        label_color=color("Color de la etiqueta", "#cbd5e1"), x=num("Centro horizontal", 0, 1, 0.5),
        y=num("Centro vertical", 0, 1, 0.5), size=num("Tamaño de la cifra", 0.05, 0.4, 0.2),
    ),
    [
        {
            "id": "number", "type": "text", "text": "{prefix}{value}{suffix}", "decimals": P("decimals"),
            "value": P("number"), "font": P("font"), "style": "Bold", "color": P("color"), "size": P("size"),
            "x": P("x"), "y": P("y"), "shadow": {"color": "#00000099", "blur": 0.012, "dx": 0, "dy": 0.005},
            "keys": {
                "value": K((sec(0), 0), (sec(1.4), P("number"), "ease_out_cubic")),
                "opacity": K((sec(0), 0), (sec(0.3), 1, "ease_out"), *FADE_OUT),
            },
        },
        {
            "id": "label", "type": "text", "text": P("label"), "font": P("font"), "style": "Regular",
            "color": P("label_color"), "size": 0.04, "x": P("x"), "y": {"$add": [P("y"), {"$mul": [P("size"), 0.72]}]},
            "keys": {"opacity": K((sec(0.3), 0), (sec(0.8), 1, "ease_out"), *FADE_OUT)},
        },
    ],
)  # fmt: skip

template(
    "highlight", "Frase resaltada", "Frase sobre un marcador de color que se despliega de izquierda a derecha.",
    dict(
        text=text("Texto", "Idea clave", 80), font=font_param(), color=color("Color del texto", "#111827"),
        marker=color("Color del marcador", "#ffe600"), size=num("Tamaño", 0.03, 0.2, 0.07),
        x=num("Posición horizontal", 0, 1, 0.5), y=num("Posición vertical", 0, 1, 0.5),
    ),
    [
        {
            "id": "phrase", "type": "text", "text": P("text"), "font": P("font"), "style": "Bold", "color": P("color"),
            "size": P("size"), "x": P("x"), "y": P("y"), "ax": 0.5, "max_width_frac": 0.8, "align": "center",
            "bg": {"color": P("marker"), "padding": 0.014, "radius": 0.01},
            "keys": {
                "scale_x": K((sec(0), 0.02), (sec(0.5), 1, "ease_out_cubic")),
                "opacity": K((sec(0), 1), *FADE_OUT),
            },
        }
    ],
)  # fmt: skip

template(
    "process", "Diagrama de proceso", "Tres pasos conectados por flechas que aparecen en secuencia.",
    dict(
        step1=text("Paso 1", "Paso uno", 30), step2=text("Paso 2", "Paso dos", 30), step3=text("Paso 3", "Paso tres", 30),
        font=font_param(), panel=color("Fondo de los pasos", "#101827"), accent=color("Color de las flechas", "#1a73e8"),
        text_color=color("Texto", "#ffffff"), y=num("Posición vertical", 0.1, 0.9, 0.5),
    ),
    [
        *[
            {
                "id": f"step{i + 1}", "type": "group", "x": [0.2, 0.5, 0.8][i], "y": P("y"),
                "keys": {
                    "scale": K((sec(0.4 * i), 0.8), (sec(0.4 * i + 0.4), 1, "ease_out_back")),
                    "opacity": K((sec(0.4 * i), 0), (sec(0.4 * i + 0.3), 1, "ease_out"), *FADE_OUT),
                },
                "children": [
                    {"id": f"box{i + 1}", "type": "shape", "shape": "rect", "x": 0, "y": 0, "width_frac": 0.22,
                     "height": 0.16, "radius": 0.02, "fill": P("panel")},
                    {"id": f"num{i + 1}", "type": "text", "text": str(i + 1), "font": P("font"), "style": "Bold",
                     "color": P("accent"), "size": 0.04, "x": 0, "y": -0.045},
                    {"id": f"txt{i + 1}", "type": "text", "text": P(f"step{i + 1}"), "font": P("font"),
                     "style": "Bold", "color": P("text_color"), "size": 0.034, "x": 0, "y": 0.03,
                     "max_width_frac": 0.2, "align": "center"},
                ],
            }
            for i in range(3)
        ],
        *[
            {
                "id": f"link{i + 1}", "type": "shape", "shape": "arrow", "x": [0.325, 0.605][i], "y": P("y"),
                "dx": 0.15, "dy": 0, "head": 0.035, "stroke": {"color": P("accent"), "width": 0.008},
                "keys": {
                    "draw": K((sec(0.4 * i + 0.5), 0), (sec(0.4 * i + 0.9), 1, "ease_out_cubic")),
                    "opacity": K((sec(0), 1), *FADE_OUT),
                },
            }
            for i in range(2)
        ],
    ],
)  # fmt: skip

template(
    "compare", "Comparativa", "Dos columnas con título y texto para comparar dos opciones.",
    dict(
        left_title=text("Título izquierdo", "Antes", 30), left_text=text("Texto izquierdo", "Manual y lento", 100),
        right_title=text("Título derecho", "Después", 30), right_text=text("Texto derecho", "Automático y rápido", 100),
        font=font_param(), left_color=color("Color izquierdo", "#64748b"), right_color=color("Color derecho", "#1a73e8"),
        text_color=color("Texto", "#ffffff"), y=num("Posición vertical", 0.15, 0.85, 0.5),
    ),
    [
        *[
            {
                "id": f"col{side}", "type": "group", "x": [0.28, 0.72][i], "y": P("y"),
                "keys": {
                    "x": K((sec(0), [0.2, 0.8][i]), (sec(0.5), [0.28, 0.72][i], "ease_out_cubic")),
                    "opacity": K((sec(0), 0), (sec(0.35), 1, "ease_out"), *FADE_OUT),
                },
                "children": [
                    {"id": f"panel{side}", "type": "shape", "shape": "rect", "x": 0, "y": 0, "width_frac": 0.4,
                     "height": 0.36, "radius": 0.02, "fill": P(f"{side}_color")},
                    {"id": f"title{side}", "type": "text", "text": P(f"{side}_title"), "font": P("font"),
                     "style": "Bold", "color": P("text_color"), "size": 0.055, "x": 0, "y": -0.095,
                     "max_width_frac": 0.36},
                    {"id": f"text{side}", "type": "text", "text": P(f"{side}_text"), "font": P("font"),
                     "style": "Regular", "color": P("text_color"), "size": 0.034, "x": 0, "y": 0.06,
                     "max_width_frac": 0.34, "align": "center"},
                ],
            }
            for i, side in enumerate(("left", "right"))
        ],
    ],
)  # fmt: skip


def bar_nodes() -> list[dict]:
    nodes: list[dict] = []
    base = 0.72
    for i in range(3):
        x = [0.3, 0.5, 0.7][i]
        value = P(f"value{i + 1}")
        grown = {"$mul": [value, 0.0042]}
        nodes.append(
            {
                "id": f"bar{i + 1}",
                "type": "shape",
                "shape": "rect",
                "x": x,
                "y": base,
                "ay": 1,
                "width": 0.14,
                "height": 0,
                "radius": 0.008,
                "fill": P("color"),
                "keys": {
                    "height": K((sec(0.15 * i), 0), (sec(0.15 * i + 0.9), grown, "ease_out_cubic")),
                    "opacity": K((sec(0), 1), *FADE_OUT),
                },
            }
        )
        nodes.append(
            {
                "id": f"value{i + 1}",
                "type": "text",
                "text": "{value}",
                "decimals": 0,
                "value": value,
                "font": P("font"),
                "style": "Bold",
                "color": P("text_color"),
                "size": 0.04,
                "x": x,
                "y": base - 0.012,
                "ay": 1,
                "keys": {
                    "value": K((sec(0.15 * i), 0), (sec(0.15 * i + 0.9), value, "ease_out_cubic")),
                    "y": K(
                        (sec(0.15 * i), base - 0.012),
                        (sec(0.15 * i + 0.9), {"$add": [base - 0.012, {"$mul": [value, -0.0042]}]}, "ease_out_cubic"),
                    ),
                    "opacity": K((sec(0), 1), *FADE_OUT),
                },
            }
        )
        nodes.append(
            {
                "id": f"label{i + 1}",
                "type": "text",
                "text": P(f"label{i + 1}"),
                "font": P("font"),
                "style": "Regular",
                "color": P("text_color"),
                "size": 0.034,
                "x": x,
                "y": base + 0.04,
                "max_width_frac": 0.18,
                "keys": {"opacity": K((sec(0), 1), *FADE_OUT)},
            }
        )
    return nodes


template(
    "bar-chart", "Gráfico de barras", "Tres barras que crecen hasta su valor (de 0 a 100).",
    dict(
        label1=text("Etiqueta 1", "A", 20), value1=num("Valor 1", 0, 100, 40),
        label2=text("Etiqueta 2", "B", 20), value2=num("Valor 2", 0, 100, 70),
        label3=text("Etiqueta 3", "C", 20), value3=num("Valor 3", 0, 100, 55),
        font=font_param(), color=color("Color de las barras", "#1a73e8"), text_color=color("Texto", "#ffffff"),
    ),
    bar_nodes(),
)  # fmt: skip


if __name__ == "__main__":
    print("Plugins incluidos generados en", OUT)
