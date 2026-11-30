"""Máscaras de clip con borde suave: rectángulo y elipse (Fase 6) y, desde la Fase 9, rectángulo redondeado, polígono
regular, estrella y polígono libre, combinables entre sí (sumar, restar, intersecar).

La máscara recorta la imagen del clip: lo de fuera se vuelve transparente y deja ver las capas de abajo. Se calcula como
una imagen en escala de grises (PGM) que FFmpeg usa de canal alfa. La vista previa usa la misma fórmula (la misma función
portada a TypeScript en `render/mask.ts`; una prueba compara ambas con valores de referencia).

Coordenadas: `x`, `y` = centro y `w`, `h` = tamaño, todos como fracción del fotograma. `feather` es la anchura del borde
suave: en rect y ellipse, como fracción del radio (fórmula original); en las formas nuevas, como fracción de la mitad del
lado menor de la forma (distancia con signo en unidades del lado menor del fotograma).

Formas: rect, ellipse · rounded (`radius` 0–1 de la esquina) · polygon (`sides` 3–12, `rotation` en grados) ·
star (`sides` puntas 3–12, `inner` 0,1–0,95) · free (`points`: 3–64 puntos [x, y] como fracción del fotograma).
`also`: hasta 4 formas más, cada una con su `op` («add», «subtract», «intersect»).
"""

from __future__ import annotations

import math

import numpy as np

from vedit_core.errors import VeditError

SHAPES = ("rect", "ellipse", "rounded", "polygon", "star", "free")
LEGACY = ("rect", "ellipse")
OPS = ("add", "subtract", "intersect")
DEFAULT = {"shape": "ellipse", "x": 0.5, "y": 0.5, "w": 0.6, "h": 0.6, "feather": 0.05, "invert": False}
SHAPE_DEFAULTS = {"radius": 0.3, "sides": 5, "rotation": 0.0, "inner": 0.5}
_RANGES = {
    "x": (0.0, 1.0), "y": (0.0, 1.0), "w": (0.01, 2.0), "h": (0.01, 2.0), "feather": (0.0, 0.5),
    "radius": (0.0, 1.0), "rotation": (-360.0, 360.0), "inner": (0.1, 0.95),
}  # fmt: skip
MAX_ALSO, MAX_POINTS = 4, 64
_BASE_KEYS = set(DEFAULT) | set(SHAPE_DEFAULTS) | {"points", "also"}
_ALSO_KEYS = (_BASE_KEYS - {"also", "invert"}) | {"op"}


def _bad(message: str) -> VeditError:
    return VeditError("timeline.bad_param", message)


def _number(m: dict, key: str, where: str) -> None:
    lo, hi = _RANGES[key]
    v = m.get(key, DEFAULT.get(key, SHAPE_DEFAULTS.get(key)))
    if isinstance(v, bool) or not isinstance(v, int | float) or not lo <= v <= hi:
        raise _bad(f"«{key}» de {where} debe estar entre {lo:g} y {hi:g}.")


def _validate_shape(m: object, where: str, allowed: set[str]) -> None:
    if not isinstance(m, dict):
        raise _bad(f"{where.capitalize()} debe ser un objeto {{shape, x, y, w, h, feather…}}.")
    unknown = set(m) - allowed
    if unknown:
        raise _bad(f"Propiedad desconocida en {where}: {sorted(unknown)[0]}.")
    shape = m.get("shape", "ellipse")
    if shape not in SHAPES:
        raise _bad(f"La forma de {where} debe ser una de: {', '.join(SHAPES)}.")
    for key in ("x", "y", "w", "h", "feather"):
        _number(m, key, where)
    if shape == "rounded":
        _number(m, "radius", where)
    if shape in ("polygon", "star"):
        sides = m.get("sides", SHAPE_DEFAULTS["sides"])
        if isinstance(sides, bool) or not isinstance(sides, int) or not 3 <= sides <= 12:
            raise _bad(f"Los lados (o puntas) de {where} deben ser un entero entre 3 y 12.")
        _number(m, "rotation", where)
    if shape == "star":
        _number(m, "inner", where)
    if shape == "free":
        pts = m.get("points")
        if not isinstance(pts, list) or not 3 <= len(pts) <= MAX_POINTS:
            raise _bad(f"El polígono libre de {where} necesita entre 3 y {MAX_POINTS} puntos [x, y].")
        for p in pts:
            if (
                not isinstance(p, list | tuple) or len(p) != 2
                or any(isinstance(c, bool) or not isinstance(c, int | float) or not -0.5 <= c <= 1.5 for c in p)
            ):  # fmt: skip
                raise _bad(f"Cada punto de {where} debe ser [x, y] (fracciones del fotograma, entre −0,5 y 1,5).")


def validate(mask: object) -> None:
    _validate_shape(mask, "la máscara", _BASE_KEYS)
    assert isinstance(mask, dict)
    if "invert" in mask and not isinstance(mask["invert"], bool):
        raise _bad("«invert» de la máscara debe ser sí o no.")
    also = mask.get("also", [])
    if not isinstance(also, list) or len(also) > MAX_ALSO:
        raise _bad(f"«also» debe ser una lista de hasta {MAX_ALSO} formas.")
    for i, extra in enumerate(also, 1):
        _validate_shape(extra, f"la forma extra {i}", _ALSO_KEYS)
        if extra.get("op", "add") not in OPS:
            raise _bad(f"La operación de la forma extra {i} debe ser una de: {', '.join(OPS)}.")


# ---- Forma única -------------------------------------------------------------------------------------------------------------


def _legacy_alpha(m: dict, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    dx = (u - m["x"]) / (m["w"] / 2)
    dy = (v - m["y"]) / (m["h"] / 2)
    r = np.hypot(dx, dy) if m["shape"] == "ellipse" else np.maximum(np.abs(dx), np.abs(dy))
    f = max(m["feather"], 1e-6)
    return np.clip((1.0 - r) / f * 0.5 + 0.5, 0.0, 1.0) if m["feather"] > 0 else (r <= 1.0).astype(np.float64)


def regular_polygon(sides: int, rotation_deg: float, inner: float | None = None) -> list[tuple[float, float]]:
    """Vértices de un polígono (o estrella si hay `inner`) de radio 1; el primero apunta hacia arriba más `rotation`."""
    n = sides * (2 if inner else 1)
    out = []
    for i in range(n):
        ang = np.radians(rotation_deg) + 2 * np.pi * i / n - np.pi / 2
        r = 1.0 if not inner or i % 2 == 0 else inner
        out.append((float(r * np.cos(ang)), float(r * np.sin(ang))))
    return out


def _polygon_sd(px: np.ndarray, py: np.ndarray, pts: list[tuple[float, float]]) -> np.ndarray:
    """Distancia con signo (negativa dentro) de cada punto al polígono `pts`."""
    dist = np.full(px.shape, np.inf)
    inside = np.zeros(px.shape, dtype=bool)
    for i in range(len(pts)):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % len(pts)]
        ex, ey = bx - ax, by - ay
        length2 = max(ex * ex + ey * ey, 1e-12)
        t = np.clip(((px - ax) * ex + (py - ay) * ey) / length2, 0.0, 1.0)
        dist = np.minimum(dist, np.hypot(px - (ax + t * ex), py - (ay + t * ey)))
        crosses = (ay > py) != (by > py)
        x_at = ax + (py - ay) / (by - ay + (by == ay) * 1e-12) * ex
        inside ^= crosses & (px < x_at)
    return np.where(inside, -dist, dist)


def _soft(sd: np.ndarray, feather_units: float) -> np.ndarray:
    if feather_units <= 0:
        return (sd <= 0).astype(np.float64)
    return np.clip(0.5 - sd / (2 * feather_units), 0.0, 1.0)


def _shape_alpha(m: dict, width: int, height: int, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    if m["shape"] in LEGACY:
        return _legacy_alpha(m, u, v)
    s = min(width, height)
    px, py = (u - m["x"]) * width / s, (v - m["y"]) * height / s  # unidades del lado menor del fotograma
    hw, hh = m["w"] / 2 * width / s, m["h"] / 2 * height / s
    half = min(hw, hh)
    if m["shape"] == "rounded":
        r = m["radius"] * half
        qx, qy = np.abs(px) - (hw - r), np.abs(py) - (hh - r)
        sd = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r
    elif m["shape"] in ("polygon", "star"):
        pts = [
            (x * half, y * half)
            for x, y in regular_polygon(m["sides"], m["rotation"], m["inner"] if m["shape"] == "star" else None)
        ]
        sd = _polygon_sd(px, py, pts)
    else:  # free: puntos absolutos del fotograma
        abs_px, abs_py = u * width / s, v * height / s
        pts = [(x * width / s, y * height / s) for x, y in m["points"]]
        sd = _polygon_sd(abs_px, abs_py, pts)
        half = 0.5
    return _soft(sd, m["feather"] * half)


def _full(shape: dict) -> dict:
    return {**DEFAULT, **SHAPE_DEFAULTS, **shape}


def alpha(mask: dict, width: int, height: int) -> np.ndarray:
    """Matriz (alto × ancho) de float 0–1 con la opacidad de la máscara en cada píxel."""
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float64)
    u, v = (xs + 0.5) / width, (ys + 0.5) / height
    m = _full(mask)
    a = _shape_alpha(m, width, height, u, v)
    for extra in mask.get("also", []):
        b = _shape_alpha(_full(extra), width, height, u, v)
        op = extra.get("op", "add")
        a = np.maximum(a, b) if op == "add" else a * (1.0 - b) if op == "subtract" else np.minimum(a, b)
    return 1.0 - a if m["invert"] else a


PGM_BUDGET = 6_000_000  # (píxeles × bordes) por máscara: por encima, se calcula a menor tamaño


def _cost(mask: dict) -> int:
    """Trabajo relativo de calcular la máscara: píxeles × (bordes de sus formas + 1)."""

    def edges(m: dict) -> int:
        shape = m.get("shape", "ellipse")
        if shape in LEGACY:
            return 0
        if shape == "free":
            return len(m.get("points") or [])
        n = (
            m.get("sides", SHAPE_DEFAULTS["sides"]) * (2 if shape == "star" else 1)
            if shape in ("polygon", "star")
            else 4
        )
        return n

    return sum(edges(m) + 1 for m in [mask, *mask.get("also", [])])


def reduction(mask: dict, width: int, height: int) -> int:
    """Factor entero (1–4) por el que se reduce la imagen de la máscara para que calcularla no tarde segundos."""
    cost = width * height * _cost(mask)
    return 1 if cost <= PGM_BUDGET else min(4, math.ceil(math.sqrt(cost / PGM_BUDGET)))


def pgm(mask: dict, width: int, height: int) -> bytes:
    """Máscara como imagen PGM de 8 bits (lo que lee FFmpeg con el demuxer de imágenes).

    Las formas con muchos bordes (polígonos, estrellas, formas libres, combinaciones) se calculan a una fracción del tamaño
    (hasta 1/4): FFmpeg la escala al tamaño de la imagen del clip y el borde queda igual de suave (los bordes duros salen
    con un poco de suavizado, como un antialiasing)."""
    k = reduction(mask, width, height)
    w, h = -(-width // k), -(-height // k)
    data = np.round(alpha(mask, w, h) * 255).astype(np.uint8)
    return f"P5\n{w} {h}\n255\n".encode("ascii") + data.tobytes()
