"""Corrección de color (M12): parámetros de un clip y su matemática.

Los valores se aplican sobre RGB codificado con gamma (Rec. 709, 0–1) en este orden:
  1. LUT del usuario (p. ej. de conversión de un perfil Log), mezclada con `lut_strength`.
  2. Exposición, temperatura y matiz, en luz LINEAL (gamma 2,4): ganancias por canal.
  3. Sombras y altas luces: levantan o bajan solo los tonos oscuros / claros (según la luminancia).
  4. Contraste (alrededor del gris medio) y saturación (respecto a la luminancia Rec. 709).
  5. Ruedas de color (Fase 12): sombras, medios y luces por canal, como desplazamiento, gamma y ganancia.
  6. HSL por tono (Fase 12): matiz, saturación y luminosidad de 8 franjas de color; los grises no cambian.
  7. Curva maestra (puntos de control con interpolación monótona).
Es la ÚNICA definición del color: la exportación y la vista previa usan la misma tabla 3D generada de aquí (lut.py).
"""

from __future__ import annotations

import numpy as np

GAMMA = 2.4
LUMA = np.array([0.2126, 0.7152, 0.0722])
# Pasos de luz (EV) que mueven los controles a ±100: temperatura (rojo/azul), matiz (verde) y su efecto cruzado.
TEMP_STOPS = 0.6
TINT_STOPS = 0.35
TINT_CROSS = 0.1

DEFAULTS: dict[str, float] = {
    "exposure": 0.0,  # pasos de diafragma (EV)
    "temperature": 0.0,  # −100 azul … +100 naranja
    "tint": 0.0,  # −100 verde … +100 magenta
    "shadows": 0.0,
    "highlights": 0.0,
    "contrast": 0.0,
    "saturation": 0.0,
    "lut_strength": 1.0,
}
RANGES: dict[str, tuple[float, float]] = {
    "exposure": (-3.0, 3.0),
    "temperature": (-100.0, 100.0),
    "tint": (-100.0, 100.0),
    "shadows": (-100.0, 100.0),
    "highlights": (-100.0, 100.0),
    "contrast": (-100.0, 100.0),
    "saturation": (-100.0, 100.0),
    "lut_strength": (0.0, 1.0),
}
MAX_CURVE_POINTS = 16
# Ruedas: cada una es [rojo, verde, azul] de −1 a 1. Sombras = desplazamiento (−0,25…0,25 en negro), medios = gamma
# (×0,5…×2), luces = ganancia (×0,5…×1,5): out = (ganancia · (x + desplazamiento · (1 − x)))^(1 / gamma), por canal.
WHEELS = ("lift", "gamma", "gain")
LIFT_SCALE, GAIN_SCALE = 0.25, 0.5
# HSL: franjas de color con su centro de tono (grados); cada píxel se reparte entre las dos franjas vecinas (las
# ponderaciones suman 1, sin saltos). Por franja: [matiz −30…30 grados, saturación −100…100, luminosidad −100…100].
HSL_BANDS = {"red": 0, "orange": 30, "yellow": 60, "green": 120, "cyan": 180, "blue": 240, "purple": 270, "magenta": 300}
HSL_RANGES = ((-30.0, 30.0), (-100.0, 100.0), (-100.0, 100.0))
HSL_GRAY = 0.2  # por debajo de esta saturación el ajuste se atenúa hasta cero (los grises no cambian)
KEYS = (*RANGES, "lut", "curve", "wheels", "hsl")


def _fail(message: str):
    from ..timeline.model import fail

    return fail("bad_color", message)


def validate(color: object) -> None:
    """Comprueba el objeto de color de un clip (lanza TimelineError)."""
    if not isinstance(color, dict):
        raise _fail("El color del clip debe ser un objeto.")
    for key, value in color.items():
        if key not in KEYS:
            raise _fail(f"Parámetro de color desconocido: «{key}».")
        if key == "lut":
            if not isinstance(value, str) or not value.lower().endswith(".cube"):
                raise _fail("La LUT debe ser la ruta de un archivo .cube.")
        elif key == "curve":
            validate_curve(value)
        elif key == "wheels":
            if not isinstance(value, dict) or not value or set(value) - set(WHEELS) or not all(_triple(v, -1, 1) for v in value.values()):
                raise _fail("«wheels» debe ser {lift, gamma, gain}: cada uno [rojo, verde, azul] entre −1 y 1.")
        elif key == "hsl":
            ok = isinstance(value, dict) and value and not set(value) - set(HSL_BANDS)
            if not ok or not all(isinstance(v, list | tuple) and len(v) == 3 and all(
                    _number(x) and lo <= x <= hi for x, (lo, hi) in zip(v, HSL_RANGES, strict=True)) for v in value.values()):
                raise _fail("«hsl» debe ser {franja: [matiz −30…30, saturación −100…100, luminosidad −100…100]}.")
        else:
            lo, hi = RANGES[key]
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise _fail(f"«{key}» debe ser un número.")
            if not lo <= value <= hi:
                raise _fail(f"«{key}» debe estar entre {lo:g} y {hi:g}.")


def _number(x: object) -> bool:
    return not isinstance(x, bool) and isinstance(x, int | float)


def _triple(v: object, lo: float, hi: float) -> bool:
    return isinstance(v, list | tuple) and len(v) == 3 and all(_number(x) and lo <= x <= hi for x in v)


def validate_curve(curve: object) -> None:
    if not isinstance(curve, list) or not 2 <= len(curve) <= MAX_CURVE_POINTS:
        raise _fail(f"La curva debe tener entre 2 y {MAX_CURVE_POINTS} puntos.")
    last = -1.0
    for p in curve:
        if (
            not isinstance(p, list | tuple)
            or len(p) != 2
            or any(isinstance(v, bool) or not isinstance(v, int | float) for v in p)
            or not (0 <= p[0] <= 1 and 0 <= p[1] <= 1)
        ):
            raise _fail("Cada punto de la curva debe ser [entrada, salida] entre 0 y 1.")
        if p[0] <= last:
            raise _fail("Los puntos de la curva deben estar en orden creciente de entrada.")
        last = p[0]


def is_identity(color: dict | None) -> bool:
    """¿El color no cambia nada? (sin ajustes, sin LUT y sin curva distinta de la diagonal)."""
    if not color:
        return True
    if color.get("lut"):
        return False
    if any(color.get(k, DEFAULTS[k]) != DEFAULTS[k] for k in RANGES if k != "lut_strength"):
        return False
    if any(any(c) for c in (color.get("wheels") or {}).values()):
        return False
    if any(any(v) for v in (color.get("hsl") or {}).values()):
        return False
    curve = color.get("curve")
    return not curve or all(abs(x - y) < 1e-9 for x, y in curve)


def curve_lut(curve: list, size: int = 1024) -> np.ndarray:
    """Tabla 1D de la curva maestra: interpolación cúbica monótona (Fritsch–Carlson) entre los puntos."""
    xs = np.array([p[0] for p in curve], dtype=float)
    ys = np.array([p[1] for p in curve], dtype=float)
    if xs[0] > 0:
        xs, ys = np.insert(xs, 0, 0.0), np.insert(ys, 0, ys[0])
    if xs[-1] < 1:
        xs, ys = np.append(xs, 1.0), np.append(ys, ys[-1])
    h = np.diff(xs)
    delta = np.diff(ys) / h
    m = np.zeros_like(xs)
    m[0], m[-1] = delta[0], delta[-1]
    for i in range(1, len(xs) - 1):
        m[i] = 0.0 if delta[i - 1] * delta[i] <= 0 else 2 * delta[i - 1] * delta[i] / (delta[i - 1] + delta[i])
    for i in range(len(delta)):  # limita las pendientes para no pasarse (monotonía)
        if delta[i] == 0:
            m[i] = m[i + 1] = 0.0
        else:
            a, b = m[i] / delta[i], m[i + 1] / delta[i]
            s = a * a + b * b
            if s > 9:
                t = 3 / np.sqrt(s)
                m[i], m[i + 1] = t * a * delta[i], t * b * delta[i]
    x = np.linspace(0, 1, size)
    idx = np.clip(np.searchsorted(xs, x, side="right") - 1, 0, len(xs) - 2)
    t = (x - xs[idx]) / h[idx]
    t2, t3 = t * t, t * t * t
    out = (
        (2 * t3 - 3 * t2 + 1) * ys[idx]
        + (t3 - 2 * t2 + t) * h[idx] * m[idx]
        + (-2 * t3 + 3 * t2) * ys[idx + 1]
        + (t3 - t2) * h[idx] * m[idx + 1]
    )
    return np.clip(out, 0, 1)


def white_balance_gains(temperature: float, tint: float) -> np.ndarray:
    """Ganancias lineales (R, G, B) de temperatura y matiz."""
    t, n = temperature / 100.0, tint / 100.0
    r = 2 ** (TEMP_STOPS * t + TINT_CROSS * n)
    g = 2 ** (-TINT_STOPS * n)
    b = 2 ** (-TEMP_STOPS * t + TINT_CROSS * n)
    return np.array([r, g, b])


def grade(rgb: np.ndarray, color: dict | None, user_lut: np.ndarray | None = None) -> np.ndarray:
    """Aplica el color a píxeles RGB (…, 3) con valores 0–1. `user_lut` es la tabla 3D del usuario (N, N, N, 3)."""
    c = {**DEFAULTS, **(color or {})}
    x = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 1.0)
    if user_lut is not None and c["lut_strength"] > 0:
        from .lut import apply_lut

        mixed = apply_lut(x, user_lut)
        x = x + (mixed - x) * c["lut_strength"]
    if c["exposure"] or c["temperature"] or c["tint"]:
        lin = x**GAMMA
        lin = lin * (2.0 ** c["exposure"]) * white_balance_gains(c["temperature"], c["tint"])
        x = np.clip(lin, 0.0, 1.0) ** (1 / GAMMA)
    if c["shadows"] or c["highlights"]:
        y = (x * LUMA).sum(axis=-1, keepdims=True)
        x = x + (c["shadows"] / 100) * 0.25 * (1 - y) ** 2.5 + (c["highlights"] / 100) * 0.25 * y**2.5
        x = np.clip(x, 0.0, 1.0)
    if c["contrast"]:
        x = np.clip((x - 0.5) * (1 + c["contrast"] / 100) + 0.5, 0.0, 1.0)
    if c["saturation"]:
        y = (x * LUMA).sum(axis=-1, keepdims=True)
        x = np.clip(y + (x - y) * (1 + c["saturation"] / 100), 0.0, 1.0)
    if c.get("wheels"):
        x = apply_wheels(x, c["wheels"])
    if c.get("hsl"):
        x = apply_hsl(x, c["hsl"])
    curve = c.get("curve")
    if curve and not all(abs(a - b) < 1e-9 for a, b in curve):
        table = curve_lut(curve)
        x = np.interp(x, np.linspace(0, 1, len(table)), table)
    return x


def apply_wheels(x: np.ndarray, wheels: dict) -> np.ndarray:
    """Ruedas de color: desplazamiento (sombras), gamma (medios) y ganancia (luces), por canal."""
    lift = np.array(wheels.get("lift", (0, 0, 0)), dtype=float) * LIFT_SCALE
    gain = 1 + np.array(wheels.get("gain", (0, 0, 0)), dtype=float) * GAIN_SCALE
    gamma = 2.0 ** np.array(wheels.get("gamma", (0, 0, 0)), dtype=float)
    y = np.clip(gain * (x + lift * (1 - x)), 0.0, 1.0)
    return np.clip(y ** (1 / gamma), 0.0, 1.0)


def _hsv(x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    mx, mn = x.max(axis=-1), x.min(axis=-1)
    delta = mx - mn
    safe = np.where(delta > 0, delta, 1)
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    h = np.where(mx == r, (g - b) / safe % 6, np.where(mx == g, (b - r) / safe + 2, (r - g) / safe + 4)) * 60
    h = np.where(delta > 0, h, 0.0)
    s = np.where(mx > 0, delta / np.where(mx > 0, mx, 1), 0.0)
    return h % 360, s, mx


def _rgb(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    c = v * s
    hp = (h % 360) / 60
    x = c * (1 - np.abs(hp % 2 - 1))
    z = np.zeros_like(c)
    i = np.floor(hp).astype(int) % 6
    r = np.choose(i, [c, x, z, z, x, c])
    g = np.choose(i, [x, c, c, x, z, z])
    b = np.choose(i, [z, z, x, c, c, x])
    m = v - c
    return np.stack([r + m, g + m, b + m], axis=-1)


def hsl_weights(h: np.ndarray) -> np.ndarray:
    """Peso de cada franja (en el orden de HSL_BANDS) para los tonos `h` (grados): las dos franjas vecinas se reparten el
    píxel con una transición coseno; los pesos suman 1."""
    centers = np.array(list(HSL_BANDS.values()), dtype=float)
    ext = np.append(centers, centers[0] + 360)
    hh = np.where(h < centers[0], h + 360, h)
    i = np.clip(np.searchsorted(ext, hh, side="right") - 1, 0, len(centers) - 1)
    t = (hh - ext[i]) / (ext[i + 1] - ext[i])
    w_next = 0.5 * (1 - np.cos(np.pi * t))
    weights = np.zeros((*h.shape, len(centers)))
    np.put_along_axis(weights, i[..., None], (1 - w_next)[..., None], axis=-1)
    j = (i + 1) % len(centers)
    current = np.take_along_axis(weights, j[..., None], axis=-1)
    np.put_along_axis(weights, j[..., None], current + w_next[..., None], axis=-1)
    return weights


def apply_hsl(x: np.ndarray, hsl: dict) -> np.ndarray:
    """Matiz, saturación y luminosidad por franja de tono. Los colores poco saturados se tocan menos (los grises, nada)."""
    table = np.array([hsl.get(name, (0, 0, 0)) for name in HSL_BANDS], dtype=float)
    h, s, v = _hsv(x)
    w = hsl_weights(h)
    shift, sat, lum = (w @ table[:, k] for k in range(3))
    k = np.clip(s / HSL_GRAY, 0.0, 1.0)
    h2 = h + shift * k
    s2 = np.clip(s * (1 + sat / 100 * k), 0.0, 1.0)
    v2 = np.clip(v * (1 + lum / 100 * 0.5 * k), 0.0, 1.0)
    return np.clip(_rgb(h2, s2, v2), 0.0, 1.0)
