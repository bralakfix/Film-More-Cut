"""Escenas de gráficos (M09): texto, formas, imágenes y grupos con keyframes.

Sistema de coordenadas (no depende de la resolución de exportación):
- `x`, `y`: posición del ancla del nodo como fracción del ancho y del alto del cuadro (0–1).
- Todos los tamaños (`size`, `width`, `height`, `radius`, `dx`, `dy`, grosores, márgenes…) están en «unidades de alto»:
  1,0 = el alto del cuadro. Así un círculo es un círculo en cualquier formato.
- `width_frac`/`height_frac`/`max_width_frac`: el mismo tamaño pero como fracción del ANCHO (o del alto) del cuadro, para
  barras o textos que ocupan una parte del ancho.
- Los tiempos (`start`, `end`, `keys[].t`) son flicks desde el inicio de la escena.

El dibujo lo hace un único módulo de TypeScript (`app/ui/src/render/scene`) que usan la vista previa y la exportación
offscreen: el mismo código sobre la misma escena y el mismo instante da el mismo fotograma.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator
from functools import lru_cache

from vedit_core.errors import VeditError
from vedit_core.paths import get_paths

from . import anim

SCHEMA_VERSION = 1
NODE_TYPES = ("text", "shape", "image", "group", "path")
SHAPES = ("rect", "ellipse", "line", "arrow")
ALIGNS = ("left", "center", "right")
FITS = ("contain", "cover")
MAX_NODES = 120
MAX_DEPTH = 4
MAX_TEXT = 400
MAX_KEYS = 200
MAX_PATH_POINTS = 500
_PATH_POINT_KEYS = {"x", "y", "in_x", "in_y", "out_x", "out_y"}

# Propiedades numéricas animables y su rango.
ANIMATABLE: dict[str, tuple[float, float]] = {
    "x": (-5, 5), "y": (-5, 5), "rotation": (-3600, 3600), "scale": (0, 20), "scale_x": (0, 20), "scale_y": (0, 20),
    "opacity": (0, 1), "width": (0, 20), "height": (0, 20), "width_frac": (0, 5), "height_frac": (0, 5),
    "size": (0, 5), "value": (-1e9, 1e9), "draw": (0, 1), "curve": (-1, 1), "dx": (-20, 20), "dy": (-20, 20),
}  # fmt: skip
# Propiedades fijas de cada tipo (además de las comunes y de las animables): nombre → comprobación.
COMMON = {"id", "type", "name", "start", "end", "keys", "ax", "ay", "visible", *ANIMATABLE}
TEXT_PROPS = {"text", "font", "style", "color", "align", "line_height", "max_width_frac", "stroke", "shadow", "bg",
              "decimals"}  # fmt: skip
SHAPE_PROPS = {"shape", "fill", "stroke", "radius", "head"}
IMAGE_PROPS = {"src", "fit", "radius"}
GROUP_PROPS = {"children"}
PATH_PROPS = {"points", "closed", "fill", "stroke"}
PROPS = {
    "text": COMMON | TEXT_PROPS,
    "shape": COMMON | SHAPE_PROPS,
    "image": COMMON | IMAGE_PROPS,
    "group": COMMON | GROUP_PROPS,
    "path": COMMON | PATH_PROPS,
}
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")
_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_SRC = re.compile(r"^(asset|media):[A-Za-z0-9_./ -]{1,200}$")


def fail(code: str, message: str, detail: str | None = None) -> VeditError:
    return VeditError(f"scene.{code}", message, detail)


@lru_cache(maxsize=1)
def font_index() -> dict[str, set[str]]:
    """Familias y estilos instalados en assets/fonts."""
    path = get_paths().assets / "fonts" / "fonts.json"
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    out: dict[str, set[str]] = {}
    for row in rows:
        out.setdefault(row["family"], set()).add(row["style"])
    return out


def walk(nodes: list[dict], depth: int = 1) -> Iterator[tuple[dict, int]]:
    for node in nodes:
        yield node, depth
        if node.get("type") == "group":
            yield from walk(node.get("children") or [], depth + 1)


def _number(value: object, where: str, lo: float = -math.inf, hi: float = math.inf) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise fail("bad_value", f"{where} debe ser un número.")
    if not lo <= value <= hi:
        raise fail("bad_value", f"{where} debe estar entre {lo:g} y {hi:g}.")
    return float(value)


def _color(value: object, where: str) -> None:
    if not (isinstance(value, str) and _COLOR.match(value)):
        raise fail("bad_color", f"{where} debe ser un color #RRGGBB o #RRGGBBAA.")


def _check_stroke(value: object, where: str) -> None:
    if value is None:
        return
    if not isinstance(value, dict) or set(value) - {"color", "width"}:
        raise fail("bad_value", f"{where} debe ser {{color, width}}.")
    _color(value.get("color"), f"{where}.color")
    _number(value.get("width"), f"{where}.width", 0, 1)


def _check_keys(node: dict, where: str) -> None:
    keys = node.get("keys")
    if keys is None:
        return
    if not isinstance(keys, dict):
        raise fail("bad_keys", f"{where}: «keys» debe ser un objeto.")
    for prop, points in keys.items():
        if prop not in ANIMATABLE:
            raise fail("bad_keys", f"{where}: «{prop}» no se puede animar.")
        if not isinstance(points, list) or not 1 <= len(points) <= MAX_KEYS:
            raise fail("bad_keys", f"{where}: los keyframes de «{prop}» deben ser entre 1 y {MAX_KEYS}.")
        last = -1
        lo, hi = ANIMATABLE[prop]
        for p in points:
            if not isinstance(p, dict) or isinstance(p.get("t"), bool) or not isinstance(p.get("t"), int) or p["t"] < 0:
                raise fail("bad_keys", f"{where}: un keyframe de «{prop}» no tiene un tiempo válido.")
            if p["t"] <= last:
                raise fail("bad_keys", f"{where}: los keyframes de «{prop}» deben ir en orden y sin repetir instante.")
            last = p["t"]
            _number(p.get("v"), f"{where}: el valor de un keyframe de «{prop}»", lo, hi)
            if p.get("ease", "linear") not in anim.EASES:
                raise fail("bad_keys", f"{where}: suavización desconocida «{p.get('ease')}».")


def _check_node(node: dict, depth: int, seen: set[str]) -> None:
    if not isinstance(node, dict):
        raise fail("bad_node", "Cada nodo de la escena debe ser un objeto.")
    kind = node.get("type")
    if kind not in NODE_TYPES:
        raise fail("bad_node", f"Tipo de nodo desconocido: «{kind}».")
    nid = node.get("id")
    where = f"Nodo «{nid}»"
    if not (isinstance(nid, str) and _ID.match(nid)):
        raise fail("bad_node", "Cada nodo necesita un «id» (letras, dígitos, «.», «_» y «-»).")
    if nid in seen:
        raise fail("duplicate_id", f"Nodo repetido: «{nid}».")
    seen.add(nid)
    if depth > MAX_DEPTH:
        raise fail("too_deep", f"Los grupos no pueden anidarse más de {MAX_DEPTH} niveles.")
    unknown = set(node) - PROPS[kind]
    if unknown:
        raise fail("bad_node", f"{where}: propiedad no válida para un nodo «{kind}»: {sorted(unknown)[0]}.")
    for prop, (lo, hi) in ANIMATABLE.items():
        if prop in node:
            _number(node[prop], f"{where}: «{prop}»", lo, hi)
    for prop in ("ax", "ay"):
        if prop in node:
            _number(node[prop], f"{where}: «{prop}»", 0, 1)
    for prop in ("start", "end"):
        if prop in node and (isinstance(node[prop], bool) or not isinstance(node[prop], int) or node[prop] < 0):
            raise fail("bad_value", f"{where}: «{prop}» debe ser un tiempo en flicks.")
    if "start" in node and "end" in node and node["end"] <= node["start"]:
        raise fail("bad_value", f"{where}: «end» debe ser posterior a «start».")
    if "visible" in node and not isinstance(node["visible"], bool):
        raise fail("bad_value", f"{where}: «visible» debe ser verdadero o falso.")
    _check_keys(node, where)

    if kind == "text":
        text = node.get("text", "")
        if not isinstance(text, str) or len(text) > MAX_TEXT:
            raise fail("bad_value", f"{where}: el texto debe ser una cadena de hasta {MAX_TEXT} caracteres.")
        family = node.get("font", "Montserrat")
        fonts = font_index()
        if family not in fonts:
            raise fail("bad_font", f"{where}: la fuente «{family}» no está instalada.")
        if node.get("style", "Regular") not in fonts[family]:
            raise fail("bad_font", f"{where}: «{family}» no tiene el estilo «{node.get('style')}».")
        if node.get("align", "center") not in ALIGNS:
            raise fail("bad_value", f"{where}: la alineación debe ser una de {', '.join(ALIGNS)}.")
        if "color" in node:
            _color(node["color"], f"{where}: «color»")
        if "line_height" in node:
            _number(node["line_height"], f"{where}: «line_height»", 0.5, 3)
        if "max_width_frac" in node:
            _number(node["max_width_frac"], f"{where}: «max_width_frac»", 0.02, 2)
        if "decimals" in node:
            _number(node["decimals"], f"{where}: «decimals»", 0, 6)
        _check_stroke(node.get("stroke"), f"{where}: «stroke»")
        shadow = node.get("shadow")
        if shadow is not None:
            if not isinstance(shadow, dict) or set(shadow) - {"color", "blur", "dx", "dy"}:
                raise fail("bad_value", f"{where}: «shadow» debe ser {{color, blur, dx, dy}}.")
            _color(shadow.get("color"), f"{where}: «shadow.color»")
            for k in ("blur", "dx", "dy"):
                _number(shadow.get(k, 0), f"{where}: «shadow.{k}»", -1, 1)
        bg = node.get("bg")
        if bg is not None:
            if not isinstance(bg, dict) or set(bg) - {"color", "padding", "radius"}:
                raise fail("bad_value", f"{where}: «bg» debe ser {{color, padding, radius}}.")
            _color(bg.get("color"), f"{where}: «bg.color»")
            _number(bg.get("padding", 0), f"{where}: «bg.padding»", 0, 1)
            _number(bg.get("radius", 0), f"{where}: «bg.radius»", 0, 1)
    elif kind == "shape":
        if node.get("shape") not in SHAPES:
            raise fail("bad_node", f"{where}: «shape» debe ser una de {', '.join(SHAPES)}.")
        for prop in ("fill",):
            if node.get(prop) is not None:
                _color(node[prop], f"{where}: «{prop}»")
        _check_stroke(node.get("stroke"), f"{where}: «stroke»")
        if "radius" in node:
            _number(node["radius"], f"{where}: «radius»", 0, 5)
        if "head" in node:
            _number(node["head"], f"{where}: «head»", 0, 1)
    elif kind == "image":
        if not (isinstance(node.get("src"), str) and _SRC.match(node["src"]) and ".." not in node["src"]):
            raise fail("bad_src", f"{where}: «src» debe ser «asset:ruta» o «media:id».")
        if node.get("fit", "contain") not in FITS:
            raise fail("bad_value", f"{where}: «fit» debe ser {' o '.join(FITS)}.")
        if "radius" in node:
            _number(node["radius"], f"{where}: «radius»", 0, 5)
    elif kind == "group":
        if not isinstance(node.get("children"), list):
            raise fail("bad_node", f"{where}: un grupo necesita «children».")
    elif kind == "path":
        pts = node.get("points")
        if not isinstance(pts, list) or not 2 <= len(pts) <= MAX_PATH_POINTS:
            raise fail("bad_value", f"{where}: «points» debe ser una lista de entre 2 y {MAX_PATH_POINTS} puntos.")
        for idx, pt in enumerate(pts):
            pwhere = f"{where}: «points[{idx}]»"
            if not isinstance(pt, dict) or "x" not in pt or "y" not in pt or (set(pt) - _PATH_POINT_KEYS):
                raise fail(
                    "bad_value", f"{pwhere} debe tener {{x, y}} y controles opcionales {{in_x, in_y, out_x, out_y}}."
                )
            for coord in _PATH_POINT_KEYS:
                if coord in pt:
                    _number(pt[coord], f"{pwhere}.{coord}", -20, 20)
        if "closed" in node and not isinstance(node["closed"], bool):
            raise fail("bad_value", f"{where}: «closed» debe ser verdadero o falso.")
        if node.get("fill") is not None:
            _color(node["fill"], f"{where}: «fill»")
        _check_stroke(node.get("stroke"), f"{where}: «stroke»")


def validate_scene(scene: object) -> None:
    """Comprobación completa de una escena (lanza VeditError con un mensaje comprensible)."""
    if not isinstance(scene, dict) or scene.get("schema_version") != SCHEMA_VERSION:
        raise fail("bad_scene", "La escena no tiene el formato esperado (schema_version 1).")
    unknown = set(scene) - {"schema_version", "name", "background", "nodes"}
    if unknown:
        raise fail("bad_scene", f"Propiedad desconocida en la escena: {sorted(unknown)[0]}.")
    if scene.get("background") is not None:
        _color(scene["background"], "El fondo de la escena")
    nodes = scene.get("nodes")
    if not isinstance(nodes, list):
        raise fail("bad_scene", "La escena necesita una lista «nodes».")
    seen: set[str] = set()
    count = 0
    for node, depth in walk(nodes):
        _check_node(node, depth, seen)
        count += 1
        if count > MAX_NODES:
            raise fail("too_big", f"Una escena admite hasta {MAX_NODES} nodos.")


def empty_scene() -> dict:
    return {"schema_version": SCHEMA_VERSION, "nodes": []}


# ---- Análisis -----------------------------------------------------------------------------------------


def is_static(scene: dict, t0: int, t1: int) -> bool:
    """¿La escena se ve igual durante todo [t0, t1]? Entonces basta renderizar un solo fotograma."""
    for node, _ in walk(scene["nodes"]):
        for edge in ("start", "end"):
            if edge in node and t0 < node[edge] <= t1:
                return False
        for points in (node.get("keys") or {}).values():
            if not anim.constant_over(points, t0, t1):
                return False
    return True


def image_sources(scene: dict) -> list[str]:
    """Orígenes de imagen (`asset:` / `media:`) que usa la escena."""
    return sorted({n["src"] for n, _ in walk(scene["nodes"]) if n.get("type") == "image"})
