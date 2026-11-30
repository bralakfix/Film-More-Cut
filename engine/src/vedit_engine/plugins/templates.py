"""Plantillas de filtros de FFmpeg de los plugins declarativos (efectos y transiciones).

Un plugin declarativo es solo datos. Su `ffmpeg_filter` es una cadena de filtros con huecos `{parametro}` que se rellenan
con valores YA VALIDADOS contra el `config_schema` del plugin (números dentro de su rango, opciones de una lista, colores
`#RRGGBB`). Así ni la plantilla ni los parámetros pueden inyectar filtros, rutas ni opciones: solo se admiten filtros de
una lista cerrada, y los que leen archivos exigen un permiso declarado en el manifiesto.
"""

from __future__ import annotations

import re
from pathlib import Path

from vedit_core.errors import VeditError

# Filtros puros (no leen archivos, no ejecutan código ajeno). Cualquier otro filtro se rechaza.
ALLOWED_FILTERS = frozenset(
    {
        "avgblur", "boxblur", "chromahold", "chromakey", "colorbalance", "colorchannelmixer", "colorhold", "colorkey",
        "colorlevels", "colortemperature", "convolution", "crop", "curves", "deband", "deflicker", "despill", "drawbox", "drawgrid",
        "edgedetect", "eq", "fade", "format", "gblur", "geq", "hflip", "hqdn3d", "hue", "lenscorrection", "lutrgb",
        "lutyuv", "monochrome", "negate", "noise", "pad", "pixelize", "rotate", "scale", "setsar", "shear", "smartblur",
        "tmix", "unsharp", "vflip", "vignette", "xfade",
    }
)  # fmt: skip
# Filtros que leen un archivo: solo con el permiso indicado (alguno de la tupla).
PERMISSIONED_FILTERS: dict[str, tuple[str, ...]] = {"lut3d": ("fs.read:project", "fs.read:media")}
PATH_PERMISSIONS = ("fs.read:project", "fs.read:media")

MAX_TEMPLATE_CHARS = 2000
MAX_FILTERS = 8
PARAM_TYPES = ("number", "integer", "boolean", "string")
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_HOLE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_CHOICE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
_CHOICE_TEXT = re.compile(r"^[A-Za-z0-9_. -]{1,40}$")  # en plantillas de gráficos (p. ej. «Bebas Neue»)
# Variables que pone el núcleo (no el plugin) según el tipo.
RESERVED = {"transition": {"duration", "offset"}, "effect": set()}


def split_top_level(text: str, sep: str) -> list[str]:
    """Parte `text` por `sep` ignorando lo que está entre comillas simples, entre paréntesis o escapado con «\\»."""
    parts, buf, depth, quoted, i = [], [], 0, False, 0
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            buf.append(text[i : i + 2])
            i += 2
            continue
        if c == "'":
            quoted = not quoted
        elif not quoted:
            if c == "(":
                depth += 1
            elif c == ")":
                depth = max(0, depth - 1)
            elif c == sep and depth == 0:
                parts.append("".join(buf))
                buf = []
                i += 1
                continue
        buf.append(c)
        i += 1
    parts.append("".join(buf))
    return parts


def filter_names(template: str) -> list[str]:
    """Nombres de los filtros de una cadena (`a=1:b=2,c=3` → [a, c])."""
    return [part.split("=", 1)[0].strip() for part in split_top_level(template, ",") if part.strip()]


def check_params_schema(schema: dict | None, permissions: list[str], allow_text: bool = False) -> list[str]:
    """Reglas del `config_schema` de un plugin declarativo: solo parámetros simples con rango y valor por defecto.
    `allow_text` admite textos libres (`format: text`): solo para plantillas de gráficos, cuyo texto se dibuja pero
    nunca llega a un filtro de FFmpeg."""
    errors: list[str] = []
    props = (schema or {}).get("properties") or {}
    if not isinstance(props, dict):
        return ["«config_schema.properties» debe ser un objeto."]
    for name, spec in props.items():
        where = f"parámetro «{name}»"
        if not _NAME.match(name):
            errors.append(f"{where}: el nombre debe ser minúsculas, dígitos y «_» (máx. 32).")
            continue
        if not isinstance(spec, dict) or spec.get("type") not in PARAM_TYPES:
            errors.append(f"{where}: el tipo debe ser uno de {', '.join(PARAM_TYPES)}.")
            continue
        kind = spec["type"]
        default = spec.get("default")
        if default is None:
            errors.append(f"{where}: falta el valor por defecto.")
            continue
        if kind in ("number", "integer"):
            lo, hi = spec.get("minimum"), spec.get("maximum")
            if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (lo, hi, default)):
                errors.append(f"{where}: un número necesita «minimum», «maximum» y «default» numéricos.")
            elif not lo <= default <= hi:
                errors.append(f"{where}: el valor por defecto está fuera de su rango.")
        elif kind == "boolean":
            if not isinstance(default, bool):
                errors.append(f"{where}: el valor por defecto debe ser true o false.")
        else:  # string: lista de opciones, color o ruta de archivo
            fmt = spec.get("format")
            if spec.get("enum"):
                opts = spec["enum"]
                pattern = _CHOICE_TEXT if allow_text else _CHOICE
                if not all(isinstance(o, str) and pattern.match(o) for o in opts):
                    errors.append(f"{where}: las opciones solo admiten letras, dígitos, «.», «_» y «-».")
                elif default not in opts:
                    errors.append(f"{where}: el valor por defecto no está entre las opciones.")
            elif fmt == "color":
                if not (isinstance(default, str) and _COLOR.match(default)):
                    errors.append(f"{where}: el color por defecto debe ser #RRGGBB.")
            elif fmt == "text" and allow_text:
                limit = spec.get("maxLength")
                if not (
                    isinstance(default, str) and isinstance(limit, int) and 1 <= limit <= 200 and len(default) <= limit
                ):
                    errors.append(f"{where}: un texto necesita «maxLength» (1–200) y un valor por defecto que quepa.")
            elif fmt == "path":
                if not any(p in permissions for p in PATH_PERMISSIONS):
                    errors.append(
                        f"{where}: un archivo elegido por el usuario exige el permiso {' o '.join(PATH_PERMISSIONS)}."
                    )
            else:
                errors.append(f"{where}: un texto debe ser una lista de opciones («enum»), un color o una ruta.")
    return errors


def check_filter_template(template: str, plugin_type: str, schema: dict | None, permissions: list[str]) -> list[str]:
    """Errores de la plantilla de un efecto o una transición (lista vacía = correcta)."""
    errors: list[str] = []
    if not isinstance(template, str) or not template.strip():
        return ["El plugin no declara «ffmpeg_filter»."]
    if len(template) > MAX_TEMPLATE_CHARS:
        return [f"La plantilla de filtros supera {MAX_TEMPLATE_CHARS} caracteres."]
    if re.search(r"[\n\r;\[\]]", template):
        errors.append("La plantilla debe ser una sola cadena de filtros (sin saltos de línea, «;» ni etiquetas «[ ]»).")
    names = filter_names(template)
    if not names or len(names) > MAX_FILTERS:
        errors.append(f"La cadena debe tener entre 1 y {MAX_FILTERS} filtros.")
    for name in names:
        if name in PERMISSIONED_FILTERS:
            needed = PERMISSIONED_FILTERS[name]
            if not any(p in permissions for p in needed):
                errors.append(f"Usa «{name}», que lee archivos, y falta el permiso {' o '.join(needed)}.")
        elif name not in ALLOWED_FILTERS:
            errors.append(f"El filtro «{name}» no está permitido en plugins declarativos.")
    if plugin_type == "transition" and names != ["xfade"]:
        errors.append("Una transición debe ser exactamente un filtro «xfade».")
    known = set((schema or {}).get("properties") or {}) | RESERVED.get(plugin_type, set())
    for hole in dict.fromkeys(_HOLE.findall(template)):
        if hole not in known:
            errors.append(f"La plantilla usa «{{{hole}}}», que no es un parámetro declarado.")
    return errors


# ---- Valores ------------------------------------------------------------------------------------------


def _bad(plugin_id: str, name: str, why: str) -> VeditError:
    return VeditError("plugins.bad_param", f"Parámetro «{name}» no válido: {why}", plugin_id)


def resolve_params(plugin_id: str, schema: dict | None, given: dict | None) -> dict:
    """Parámetros completos y validados (los que faltan toman su valor por defecto)."""
    props = (schema or {}).get("properties") or {}
    given = given or {}
    unknown = set(given) - set(props)
    if unknown:
        raise _bad(plugin_id, sorted(unknown)[0], "el plugin no lo declara")
    out: dict = {}
    for name, spec in props.items():
        value = given.get(name, spec.get("default"))
        kind = spec["type"]
        if kind in ("number", "integer"):
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise _bad(plugin_id, name, "debe ser un número")
            if kind == "integer" and int(value) != value:
                raise _bad(plugin_id, name, "debe ser un entero")
            if not spec["minimum"] <= value <= spec["maximum"]:
                raise _bad(plugin_id, name, f"debe estar entre {spec['minimum']:g} y {spec['maximum']:g}")
            value = int(value) if kind == "integer" else float(value)
        elif kind == "boolean":
            if not isinstance(value, bool):
                raise _bad(plugin_id, name, "debe ser verdadero o falso")
        elif spec.get("enum"):
            if value not in spec["enum"]:
                raise _bad(plugin_id, name, f"debe ser una de: {', '.join(spec['enum'])}")
        elif spec.get("format") == "color":
            if not (isinstance(value, str) and _COLOR.match(value)):
                raise _bad(plugin_id, name, "debe ser un color #RRGGBB")
        elif spec.get("format") == "text":
            if not (isinstance(value, str) and len(value) <= spec.get("maxLength", 0)):
                raise _bad(plugin_id, name, f"debe ser un texto de hasta {spec.get('maxLength', 0)} caracteres")
        elif spec.get("format") == "path":
            if not (isinstance(value, str) and Path(value).is_absolute() and Path(value).is_file()):
                raise _bad(plugin_id, name, "debe ser la ruta de un archivo existente")
        out[name] = value
    return out


def _format(value, spec: dict) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return format(value, ".10g")
    if spec.get("format") == "color":
        return "0x" + value[1:].upper()
    if spec.get("format") == "path":
        text = str(value).replace("\\", "/")
        return text.replace(":", "\\:").replace("'", "\\'")
    return str(value)


def render_template(template: str, schema: dict | None, values: dict, extras: dict | None = None) -> str:
    """Sustituye los huecos de la plantilla por los valores validados (más las variables del núcleo en `extras`)."""
    props = (schema or {}).get("properties") or {}
    extras = extras or {}

    def fill(match: re.Match) -> str:
        name = match.group(1)
        if name in extras:
            return str(extras[name])
        return _format(values[name], props[name])

    return _HOLE.sub(fill, template)
