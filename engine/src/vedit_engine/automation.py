"""Keyframes (automatización) de parámetros de un clip: validación, interpolación y expresiones de FFmpeg.

Un clip guarda `automation = {parámetro: [{t, v, ease}]}` con `t` en flicks RELATIVOS AL INICIO DEL CLIP. Entre dos puntos
el valor se interpola según la suavización (`ease`) del punto de partida; antes del primero y después del último se
mantiene el valor de ese extremo. La MISMA función de interpolación se usa en la exportación (expresiones/curva de
FFmpeg) y en la vista previa (port a TypeScript probado con los mismos vectores).

Volumen (`volume_db`): la automatización se SUMA, en dB, al volumen fijo del clip. El resto reemplaza al valor fijo.
"""

from __future__ import annotations

import numpy as np

from vedit_core import timebase as tb

F = tb.FLICKS_PER_SECOND
EASES = (
    "linear",
    "hold",
    "ease_in",
    "ease_out",
    "ease_in_out",
    "ease_in_cubic",
    "ease_out_cubic",
    "ease_in_out_cubic",
    "bezier",  # curva fija en S (quíntica, «Muy suave»); no confundir con la Bézier editable
    "custom",  # Bézier cúbica editable: el keyframe lleva `curve` = [x1, y1, x2, y2] (como cubic-bezier de CSS)
)
CURVE_X, CURVE_Y = (0.0, 1.0), (-1.0, 2.0)  # x en el tiempo (no puede volver atrás); y admite pasarse (rebote)
CUSTOM_STEPS = 24  # tramos lineales con los que se exporta una curva editable en las expresiones de FFmpeg
# Parámetros automatizables y su rango. La escala fija (`scale`) no se anima: FFmpeg no cambia de tamaño un fotograma a
# mitad de clip. El zoom animado (Ken Burns) se hace con `zoom` + `focus_x`/`focus_y`: se amplía el cuadro entero y se
# recorta una ventana del tamaño original (ver render/plan.py).
PARAMS: dict[str, tuple[float, float]] = {
    "volume_db": (-60.0, 24.0),
    "opacity": (0.0, 1.0),
    "x": (-2.0, 2.0),
    "y": (-2.0, 2.0),
    "zoom": (1.0, 10.0),
    "focus_x": (0.0, 1.0),
    "focus_y": (0.0, 1.0),
    "rotation": (-3600.0, 3600.0),  # grados; con keyframes admite varias vueltas
}
MAX_POINTS = 4000


def cubic_bezier(u: float, curve: list[float]) -> float:
    """Bézier cúbica de (0, 0) a (1, 1) con puntos de control (x1, y1) y (x2, y2), como `cubic-bezier` de CSS: se busca
    el parámetro s con x(s) = u (Newton y, si no converge, bisección) y se devuelve y(s)."""
    x1, y1, x2, y2 = curve

    def bez(s: float, p1: float, p2: float) -> float:
        return 3 * (1 - s) ** 2 * s * p1 + 3 * (1 - s) * s * s * p2 + s**3

    s = u
    for _ in range(8):
        dx = 3 * (1 - s) ** 2 * x1 + 6 * (1 - s) * s * (x2 - x1) + 3 * s * s * (1 - x2)
        err = bez(s, x1, x2) - u
        if abs(err) < 1e-9:
            break
        if abs(dx) < 1e-6:
            lo, hi = 0.0, 1.0
            for _ in range(50):
                s = (lo + hi) / 2
                if bez(s, x1, x2) < u:
                    lo = s
                else:
                    hi = s
            break
        s = min(1.0, max(0.0, s - err / dx))
    return bez(s, y1, y2)


def ease(u: float, kind: str, curve: list[float] | None = None) -> float:
    """Factor de la interpolación para la fracción `u` (0–1) del tramo (con `custom`, según `curve`)."""
    if kind == "custom":
        return cubic_bezier(u, curve) if curve else u
    if kind == "hold":
        return 0.0
    if kind == "ease_in":
        return u * u
    if kind == "ease_out":
        return 1 - (1 - u) * (1 - u)
    if kind == "ease_in_out":
        return u * u * (3 - 2 * u)
    if kind == "ease_in_cubic":
        return u * u * u
    if kind == "ease_out_cubic":
        return 1 - (1 - u) ** 3
    if kind == "ease_in_out_cubic":
        return 4 * u * u * u if u < 0.5 else 1 - 4 * (1 - u) ** 3
    if kind == "bezier":
        return u * u * u * (10 + u * (6 * u - 15))
    return u


def value_at(points: list[dict], t: float) -> float:
    """Valor de la curva en el instante `t` (flicks relativos al clip)."""
    if t <= points[0]["t"]:
        return points[0]["v"]
    if t >= points[-1]["t"]:
        return points[-1]["v"]
    lo, hi = 0, len(points) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if points[mid]["t"] <= t:
            lo = mid
        else:
            hi = mid
    a, b = points[lo], points[hi]
    u = (t - a["t"]) / (b["t"] - a["t"])
    return a["v"] + (b["v"] - a["v"]) * ease(u, a.get("ease", "linear"), a.get("curve"))


SLICE_STEPS = 12  # subdivisiones lineales al cortar un tramo con suavización


def _eased_samples(a: dict, b: dict, lo: float, hi: float) -> list[dict]:
    """Muestras lineales de la parte [lo, hi] del tramo a→b (para conservar la forma de una suavización cortada)."""
    out = []
    for k in range(SLICE_STEPS + 1):
        t = lo + (hi - lo) * k / SLICE_STEPS
        out.append({"t": round(t), "v": value_at([a, b], t), "ease": "linear"})
    return out


def slice_points(points: list[dict], start: int, end: int) -> list[dict]:
    """Curva de la ventana [start, end] del clip, desplazada para que empiece en 0, con la misma forma.

    Al dividir, recortar o cortar un clip, los keyframes deben seguir a la imagen o el sonido. Los tramos lineales o
    «hold» se conservan exactos añadiendo puntos en los bordes con el valor interpolado; un tramo con suavización
    (ease_in/out) cortado por un borde no se puede representar con la misma curva en menos espacio, así que esa parte se
    sustituye por 12 tramos lineales (error < 0,3 % del recorrido)."""
    if not points or end <= start:
        return []
    pts = points
    segs = list(zip(pts, pts[1:], strict=False))
    absolute: list[dict] = []

    def add(p: dict) -> None:
        if absolute and absolute[-1]["t"] == p["t"]:
            absolute[-1] = p
        else:
            absolute.append(p)

    # Valores constantes antes del primer punto y después del último
    if start < pts[0]["t"] or not segs:
        add({"t": start, "v": pts[0]["v"], "ease": "linear"})
    for a, b in segs:
        lo, hi = max(a["t"], start), min(b["t"], end)
        if hi < lo or b["t"] <= start or a["t"] >= end:
            continue
        cut = lo > a["t"] or hi < b["t"]
        kind = a.get("ease", "linear")
        if cut and kind not in ("linear", "hold") and hi > lo:
            for p in _eased_samples(a, b, lo, hi):
                add(p)
            continue
        if lo == a["t"]:
            add({"t": a["t"], "v": a["v"], "ease": kind})
        else:  # el borde inicial cae dentro del tramo (lineal o hold): valor interpolado
            add({"t": lo, "v": value_at(pts, lo), "ease": kind})
        if hi == b["t"] and hi < end:
            add({"t": b["t"], "v": b["v"], "ease": b.get("ease", "linear")})
    if end >= pts[-1]["t"] and segs:
        if start > pts[-1]["t"]:
            add({"t": start, "v": pts[-1]["v"], "ease": "linear"})
        if end > pts[-1]["t"] and absolute[-1]["t"] != end:
            add({"t": end, "v": pts[-1]["v"], "ease": "linear"})
    if not absolute or absolute[0]["t"] > start:
        absolute.insert(0, {"t": start, "v": value_at(pts, start), "ease": "linear"})
    if absolute[-1]["t"] < end:
        absolute.append({"t": end, "v": value_at(pts, end), "ease": "linear"})
    return [{**p, "t": p["t"] - start} for p in absolute if start <= p["t"] <= end]


def validate(auto: object, duration: int) -> None:
    """Esquema y reglas de la automatización de un clip (lanza TimelineError)."""
    from .timeline.model import fail  # importación diferida: timeline importa este módulo

    if not isinstance(auto, dict):
        raise fail("bad_automation", "La automatización del clip no es válida.")
    for param, points in auto.items():
        if param not in PARAMS:
            raise fail("bad_automation", f"«{param}» no se puede automatizar con keyframes.")
        if not isinstance(points, list) or not 1 <= len(points) <= MAX_POINTS:
            raise fail("bad_automation", f"Los keyframes de «{param}» deben ser entre 1 y {MAX_POINTS}.")
        lo, hi = PARAMS[param]
        last_t = -1
        for p in points:
            if not isinstance(p, dict) or not isinstance(p.get("t"), int) or isinstance(p.get("t"), bool):
                raise fail("bad_automation", f"Un keyframe de «{param}» no tiene un tiempo válido.")
            v = p.get("v")
            if isinstance(v, bool) or not isinstance(v, int | float):
                raise fail("bad_automation", f"Un keyframe de «{param}» no tiene un valor numérico.")
            if not 0 <= p["t"] <= duration:
                raise fail("bad_automation", f"Un keyframe de «{param}» cae fuera del clip.")
            if p["t"] <= last_t:
                raise fail("bad_automation", f"Los keyframes de «{param}» deben estar en orden y sin repetir instante.")
            if not lo <= v <= hi:
                raise fail("bad_automation", f"Un keyframe de «{param}» debe estar entre {lo:g} y {hi:g}.")
            if p.get("ease", "linear") not in EASES:
                raise fail("bad_automation", f"Suavización desconocida en «{param}»: {p.get('ease')}.")
            if p.get("ease") == "custom" and not _valid_curve(p.get("curve")):
                raise fail("bad_automation", f"La curva de un keyframe de «{param}» debe ser [x1, y1, x2, y2] con x entre 0 y 1 "
                                             "e y entre −1 y 2.")  # fmt: skip
            last_t = p["t"]


def _valid_curve(curve: object) -> bool:
    return (
        isinstance(curve, list)
        and len(curve) == 4
        and all(isinstance(c, int | float) and not isinstance(c, bool) for c in curve)
        and all(CURVE_X[0] <= curve[i] <= CURVE_X[1] for i in (0, 2))
        and all(CURVE_Y[0] <= curve[i] <= CURVE_Y[1] for i in (1, 3))
    )


def normalize(points: list[dict]) -> list[dict]:
    """Puntos ordenados con `ease` explícito (lo que se guarda en el proyecto); `curve` solo en las curvas editables."""
    out = []
    for p in sorted(points, key=lambda p: p["t"]):
        q = {"t": int(p["t"]), "v": p["v"], "ease": p.get("ease", "linear")}
        if q["ease"] == "custom" and "curve" in p:
            q["curve"] = list(p["curve"]) if isinstance(p["curve"], list) else p["curve"]  # lo comprueba validate()
        out.append(q)
    return out


def _expand_custom(points: list[dict]) -> list[dict]:
    """Las curvas editables, en CUSTOM_STEPS tramos lineales (las expresiones de FFmpeg no pueden resolver la Bézier)."""
    if not any(p.get("ease") == "custom" for p in points[:-1]):
        return points
    out: list[dict] = []
    for a, b in zip(points, points[1:], strict=False):
        if a.get("ease") == "custom":
            for k in range(CUSTOM_STEPS):
                t = a["t"] + (b["t"] - a["t"]) * k / CUSTOM_STEPS
                out.append({"t": t, "v": value_at([a, b], t), "ease": "linear"})
        else:
            out.append(a)
    out.append(points[-1])
    return out


# ---- Exportación ---------------------------------------------------------------------------------------


def _n(x: float) -> str:
    text = f"{x:.9f}".rstrip("0").rstrip(".")
    return text or "0"


def ffmpeg_expr(points: list[dict], var: str = "t", offset_flicks: int = 0) -> str:
    """Expresión de FFmpeg con el valor de la curva en función de `var` (segundos). `offset_flicks` es el instante
    de la línea de tiempo en el que empieza el clip, cuando `var` es el tiempo de la línea de tiempo."""
    sec = lambda flicks: _n((flicks + offset_flicks) / F)  # noqa: E731
    points = _expand_custom(points)
    if len(points) == 1:
        return _n(points[0]["v"])
    expr = _n(points[-1]["v"])
    for a, b in reversed(list(zip(points, points[1:], strict=False))):
        ta, tb_ = sec(a["t"]), sec(b["t"])
        kind = a.get("ease", "linear")
        if kind == "hold":
            seg = _n(a["v"])
        else:
            u = f"(({var}-{ta})/({tb_}-{ta}))"
            shaped = {
                "linear": u,
                "ease_in": f"({u}*{u})",
                "ease_out": f"(1-(1-{u})*(1-{u}))",
                "ease_in_out": f"({u}*{u}*(3-2*{u}))",
                "ease_in_cubic": f"({u}*{u}*{u})",
                "ease_out_cubic": f"(1-(1-{u})*(1-{u})*(1-{u}))",
                "ease_in_out_cubic": f"if(lt({u},0.5),4*{u}*{u}*{u},1-4*(1-{u})*(1-{u})*(1-{u}))",
                "bezier": f"({u}*{u}*{u}*(10+{u}*(6*{u}-15)))",
            }[kind]
            seg = f"({_n(a['v'])}+({_n(b['v'] - a['v'])})*{shaped})"
        expr = f"if(lt({var},{tb_}),{seg},{expr})"
    return f"if(lt({var},{sec(points[0]['t'])}),{_n(points[0]['v'])},{expr})"


def _ease_np(u: np.ndarray, kind: str, curve: list[float] | None = None) -> np.ndarray:
    if kind == "custom":
        return np.array([cubic_bezier(float(x), curve) for x in u]) if curve else u
    if kind == "hold":
        return np.zeros_like(u)
    if kind == "ease_in":
        return u * u
    if kind == "ease_out":
        return 1 - (1 - u) * (1 - u)
    if kind == "ease_in_out":
        return u * u * (3 - 2 * u)
    if kind == "ease_in_cubic":
        return u * u * u
    if kind == "ease_out_cubic":
        return 1 - (1 - u) ** 3
    if kind == "ease_in_out_cubic":
        return np.where(u < 0.5, 4 * u * u * u, 1 - 4 * (1 - u) ** 3)
    if kind == "bezier":
        return u * u * u * (10 + u * (6 * u - 15))
    return u


def sample(points: list[dict], duration_flicks: int, rate_hz: int) -> np.ndarray:
    """Curva muestreada a `rate_hz` durante `duration_flicks` (para la envolvente de volumen de la exportación)."""
    n = max(1, int(np.ceil(duration_flicks / F * rate_hz)))
    ts = np.arange(n) * (F / rate_hz)
    out = np.full(n, float(points[0]["v"]))
    out[ts >= points[-1]["t"]] = points[-1]["v"]
    for a, b in zip(points, points[1:], strict=False):
        mask = (ts >= a["t"]) & (ts < b["t"])
        if mask.any():
            u = (ts[mask] - a["t"]) / (b["t"] - a["t"])
            out[mask] = a["v"] + (b["v"] - a["v"]) * _ease_np(u, a.get("ease", "linear"), a.get("curve"))
    return out
