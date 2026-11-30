"""Estilo de los subtítulos: valores por defecto, normalización con límites, fuentes disponibles y ajuste de líneas.

Los tamaños se expresan en % del lado CORTO del lienzo (la altura en horizontal, el ancho en vertical), para que el
mismo estilo se vea igual en 1080p, 4K o vertical. Antes era el % de la altura, y en un lienzo vertical la letra salía
1,78 veces más grande y las líneas se salían por los lados (caso del usuario, 2026-10-27).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .model import caption_error

DEFAULT_STYLE: dict = {
    "preset": "clasico",
    "name": "Clásico",
    "font": "Montserrat",
    "bold": True,
    "italic": False,
    "uppercase": False,
    "size": 5.2,
    "color": "#FFFFFF",
    "highlight_color": "#FFD400",
    "highlight_scale": 1.0,
    "outline_color": "#000000",
    "outline": 0.14,
    "shadow": 0.0,
    "shadow_color": "#000000",
    "box": False,
    "box_color": "#000000",
    "box_opacity": 0.6,
    "position": "bottom",
    "margin_v": 8.0,
    "margin_h": 8.0,
    "safe_area": 5.0,
    "mode": "conventional",
    "max_chars": 42,
    "max_lines": 2,
    "animation_in": "none",
    "animation_out": "none",
    "speaker_names": False,
    # Posición «custom» (arrastrada en el visor): centro inferior del bloque de texto, en fracción del lienzo.
    "pos_x": 0.5,
    "pos_y": 0.9,  # «Nombre: » delante de cada subtítulo con hablante (el color va aparte, por hablante)
}

ENUMS = {
    "position": ("bottom", "middle", "top", "custom"),
    "mode": ("conventional", "highlight", "word"),
    "animation_in": ("none", "fade", "pop"),
    "animation_out": ("none", "fade"),
}
RANGES = {
    "size": (2.0, 15.0),
    "outline": (0.0, 0.5),
    "shadow": (0.0, 0.5),
    "margin_v": (0.0, 40.0),
    "margin_h": (0.0, 40.0),
    "safe_area": (0.0, 15.0),
    "box_opacity": (0.0, 1.0),
    "highlight_scale": (1.0, 1.5),
    "max_chars": (12, 80),
    "max_lines": (1, 3),
    "pos_x": (0.0, 1.0),
    "pos_y": (0.0, 1.0),
}
TEXT_WIDTH_RATIO = 0.56  # ancho medio de un carácter respecto al tamaño de fuente (sans en negrita)
UPPER_WIDTH_RATIO = 0.70
COLORS = ("color", "highlight_color", "outline_color", "shadow_color", "box_color")
BOOLS = ("bold", "italic", "uppercase", "box", "speaker_names")
TEXTS = ("preset", "name", "font")
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def normalize_style(style: dict | None, base: dict | None = None, fonts: list[str] | None = None) -> dict:
    """Completa con valores por defecto y valida cada campo. Lanza un error claro con el campo y el límite."""
    merged = {**DEFAULT_STYLE, **(base or {}), **(style or {})}
    unknown = set(merged) - set(DEFAULT_STYLE)
    if unknown:
        raise caption_error("bad_style", f"Ajuste de estilo desconocido: {', '.join(sorted(unknown))}.")
    for key, options in ENUMS.items():
        if merged[key] not in options:
            raise caption_error("bad_style", f"«{key}» debe ser uno de: {', '.join(options)}.")
    for key, (lo, hi) in RANGES.items():
        v = merged[key]
        if isinstance(v, bool) or not isinstance(v, int | float) or not lo <= v <= hi:
            raise caption_error("bad_style", f"«{key}» debe estar entre {lo:g} y {hi:g}.")
    for key in COLORS:
        if not isinstance(merged[key], str) or not _HEX.match(merged[key]):
            raise caption_error("bad_style", f"«{key}» debe ser un color #RRGGBB.")
        merged[key] = merged[key].upper()
    for key in BOOLS:
        if not isinstance(merged[key], bool):
            raise caption_error("bad_style", f"«{key}» debe ser sí o no.")
    for key in TEXTS:
        if not isinstance(merged[key], str) or not merged[key].strip():
            raise caption_error("bad_style", f"«{key}» no puede estar vacío.")
    if fonts is not None and merged["font"] not in fonts:
        raise caption_error("bad_style", f"La fuente «{merged['font']}» no está instalada.")
    return merged


def font_px(style: dict, width: int, height: int) -> float:
    """Tamaño de la letra en píxeles del lienzo: `size` % de su lado corto."""
    return min(width, height) * style["size"] / 100


def fit_style(style: dict, width: int, height: int) -> dict:
    """El estilo con `max_chars` limitado a los caracteres que caben en una línea entre los márgenes laterales del
    lienzo (estimados con el ancho medio de un carácter). En horizontal suele mandar el estilo; en vertical, el ancho."""
    ratio = UPPER_WIDTH_RATIO if style["uppercase"] else TEXT_WIDTH_RATIO
    usable = width * (1 - 2 * style["margin_h"] / 100)
    fits = int(usable / (font_px(style, width, height) * ratio))
    lo = RANGES["max_chars"][0]
    return {**style, "max_chars": max(lo, min(style["max_chars"], fits))}


def list_fonts(fonts_dir: Path) -> list[dict]:
    """Familias disponibles en assets/fonts (según fonts.json) con sus estilos."""
    index = fonts_dir / "fonts.json"
    if not index.is_file():
        return []
    rows = json.loads(index.read_text(encoding="utf-8-sig"))
    families: dict[str, dict] = {}
    for r in rows:
        fam = families.setdefault(r["family"], {"family": r["family"], "styles": [], "license": r["license"]})
        fam["styles"].append(r["style"])
    return sorted(families.values(), key=lambda f: f["family"])


def load_presets(*dirs: Path) -> list[dict]:
    """Estilos guardados (los incluidos y los del usuario). Un archivo inválido se omite sin tumbar al resto."""
    out = []
    for d in dirs:
        for file in sorted(d.glob("*.json")) if d.is_dir() else []:
            try:
                data = json.loads(file.read_text(encoding="utf-8-sig"))
                style = normalize_style({k: v for k, v in data.items() if k not in ("id", "description", "builtin")})
            except Exception:  # noqa: BLE001 - cualquier archivo ilegible o con ajustes inválidos se omite
                continue
            out.append(
                {
                    "id": data.get("id", file.stem),
                    "description": data.get("description", ""),
                    "builtin": data.get("builtin", False),
                    "style": style,
                }
            )
    return out


def wrap_lines(text: str, max_chars: int, max_lines: int = 2) -> list[str]:
    """Reparte el texto en líneas equilibradas (la menos desigual posible) sin superar `max_chars` si es posible."""
    words = text.split()
    if not words:
        return [""]
    if len(text) <= max_chars or max_lines <= 1 or len(words) == 1:
        return [" ".join(words)]
    best: list[str] | None = None
    best_score = None
    # Para 2 líneas se prueba cada punto de corte; para 3, voraz sobre un objetivo equilibrado.
    if max_lines == 2 or len(text) <= max_chars * 2:
        for i in range(1, len(words)):
            a, b = " ".join(words[:i]), " ".join(words[i:])
            score = (max(len(a), len(b)) > max_chars, max(len(a), len(b)), abs(len(a) - len(b)))
            if best_score is None or score < best_score:
                best, best_score = [a, b], score
        assert best is not None
        return best
    target = -(-len(text) // max_lines)
    lines, cur = [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > max(target, 1) and len(lines) < max_lines - 1:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    lines.append(cur)
    return lines


def render_lines(text: str, max_chars: int, max_lines: int) -> list[str]:
    """Las líneas tal como se dibujan: el reparto de `wrap_lines` en `max_lines` y, si alguna no cabe en `max_chars`
    (un subtítulo hecho para horizontal visto en vertical), en las líneas que hagan falta antes que salirse del vídeo."""
    lines = wrap_lines(text, max_chars, max_lines)
    n, words = max_lines, len(text.split())
    while any(len(line) > max_chars for line in lines) and n < words:
        n += 1
        lines = wrap_lines(text, max_chars, n)
    return lines
