"""De una trayectoria seguida a keyframes del montaje (Fase 9).

El seguidor (en `vedit_ai.vision`) entrega, por cada fotograma del proyecto desde `t0`, el centro del objeto como fracción
de la imagen del medio. Aquí se convierte en ediciones normales de la línea de tiempo (keyframes de posición o de foco de
zoom), que se aplican como UNA operación deshacible y se pueden retocar a mano después.

- «Pegar un gráfico al objeto»: el clip de destino (un gráfico u otro clip por encima) se desplaza con el objeto, partiendo
  de donde el usuario lo puso: x(t) = x₀ + Δcentro × (fracción del lienzo que ocupa la imagen).
- «Seguir con el zoom»: el clip seguido se amplía y su ventana de zoom se centra en el objeto (focus_x/focus_y).
"""

from __future__ import annotations

from fractions import Fraction

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

F = tb.FLICKS_PER_SECOND
POSITION_TOLERANCE = 0.002  # fracción del lienzo: por debajo no se nota y se ahorra un keyframe
FOCUS_TOLERANCE = 0.004
MAX_SMOOTH = 31


def sample_times(track: dict) -> list[int]:
    """Instante de la línea de tiempo (flicks) de cada muestra."""
    fps = Fraction(track["fps"]["num"], track["fps"]["den"])
    return [track["t0"] + round(Fraction(i * F) / fps) for i in range(len(track["samples"]))]


def smooth(values: list[float], window: int) -> list[float]:
    """Media móvil centrada (ventana impar) que conserva los extremos: quita el temblor del seguidor."""
    if window <= 1 or len(values) < 3:
        return list(values)
    half = min(window // 2, (len(values) - 1) // 2)
    out = []
    for i in range(len(values)):
        lo, hi = max(0, i - half), min(len(values), i + half + 1)
        k = min(i - lo, hi - 1 - i)  # simétrica en los bordes
        seg = values[i - k : i + k + 1]
        out.append(sum(seg) / len(seg))
    return out


def simplify(points: list[tuple[int, float]], tolerance: float) -> list[tuple[int, float]]:
    """Quita los puntos que quedan a menos de `tolerance` de la recta entre sus vecinos conservados (Douglas-Peucker en el valor)."""
    if len(points) <= 2:
        return points
    keep = [0, len(points) - 1]
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (ta, va), (tb_, vb) = points[a], points[b]
        worst, idx = 0.0, -1
        for i in range(a + 1, b):
            t, v = points[i]
            interp = va + (vb - va) * (t - ta) / (tb_ - ta) if tb_ != ta else va
            if abs(v - interp) > worst:
                worst, idx = abs(v - interp), i
        if idx >= 0 and worst > tolerance:
            keep.append(idx)
            stack += [(a, idx), (idx, b)]
    return [points[i] for i in sorted(set(keep))]


def _keyframes(times: list[int], values: list[float], clip: dict, tolerance: float, lo: float, hi: float) -> list[dict]:
    """Keyframes {t, v} en tiempo del clip: solo los instantes que caen dentro de él, simplificados y estrictamente crecientes."""
    pts: list[tuple[int, float]] = []
    for t, v in zip(times, values, strict=True):
        rel = t - clip["timeline_start"]
        if 0 <= rel <= clip["duration"] and (not pts or rel > pts[-1][0]):
            pts.append((rel, min(hi, max(lo, v))))
    return [{"t": t, "v": round(v, 5), "ease": "linear"} for t, v in simplify(pts, tolerance)]


def _media_aspect(media: dict) -> float:
    v = (media.get("probe") or {}).get("video") or {}
    w, h = v.get("width") or 16, v.get("height") or 9
    if v.get("rotation") in (90, 270):
        w, h = h, w
    return w / h


def _check_plain(clip: dict, why: str) -> None:
    params, auto = clip.get("params") or {}, clip.get("automation") or {}
    if params.get("zoom", 1) != 1 or any(k in auto for k in ("x", "y", "zoom", "focus_x", "focus_y")):
        raise VeditError(
            "tracking.not_plain",
            f"{why}: el clip tiene zoom o keyframes de posición, y el mapeo a la pantalla ya no sería exacto. Quítalos y vuelve a intentarlo.",
        )


def _clip_by_id(doc: dict, clip_id: str) -> dict:
    for t in doc["timeline"]["tracks"]:
        for c in t["clips"]:
            if c["id"] == clip_id:
                return c
    raise VeditError("tracking.unknown_clip", "Ese clip ya no está en el proyecto.")


def follow_edits(
    doc: dict, track: dict, mode: str, target_id: str | None = None, smooth_frames: int = 5, zoom: float = 1.6,
    offset: tuple[float, float] = (0.0, 0.0),
) -> list[dict]:  # fmt: skip
    """Ediciones de la línea de tiempo que hacen que algo siga al objeto de `track`."""
    if mode not in ("graphic", "zoom"):
        raise VeditError(
            "tracking.bad_mode", "El modo debe ser «graphic» (pegar un gráfico) o «zoom» (seguir con el zoom)."
        )
    if not 1 <= smooth_frames <= MAX_SMOOTH:
        raise VeditError("tracking.bad_smooth", f"El suavizado debe estar entre 1 y {MAX_SMOOTH} fotogramas.")
    tracked = _clip_by_id(doc, track["clip_id"])
    times = sample_times(track)
    cx = smooth([s[0] for s in track["samples"]], smooth_frames)
    cy = smooth([s[1] for s in track["samples"]], smooth_frames)
    if mode == "zoom":
        if not 1.0 < zoom <= 10.0:
            raise VeditError("tracking.bad_zoom", "El zoom debe estar entre 1,0 y 10×.")
        fx = _keyframes(times, cx, tracked, FOCUS_TOLERANCE, 0.0, 1.0)
        fy = _keyframes(times, cy, tracked, FOCUS_TOLERANCE, 0.0, 1.0)
        if not fx:
            raise VeditError("tracking.outside", "La trayectoria no cae dentro de este clip.")
        return [
            {"op": "clip.update", "clip_id": tracked["id"], "params": {"zoom": zoom}},
            {"op": "clip.automation.set", "clip_id": tracked["id"], "param": "focus_x", "points": fx},
            {"op": "clip.automation.set", "clip_id": tracked["id"], "param": "focus_y", "points": fy},
        ]
    target = _clip_by_id(doc, target_id or "")
    if target["id"] == tracked["id"]:
        raise VeditError("tracking.same_clip", "Elige otro clip (por ejemplo un gráfico) para que siga al objeto.")
    _check_plain(tracked, "Para pegar un gráfico al objeto")
    media = next(m for m in doc["media"] if m["id"] == tracked["media_id"])
    st = doc["settings"]
    canvas = st["width"] / st["height"]
    src = _media_aspect(media)
    dw, dh = min(1.0, src / canvas), min(1.0, canvas / src)  # fracción del lienzo que ocupa la imagen («contain»)
    scale = (tracked.get("params") or {}).get("scale", 1.0)
    base_x = (target.get("params") or {}).get("x", 0.0) + offset[0]
    base_y = (target.get("params") or {}).get("y", 0.0) + offset[1]
    xs = [base_x + (v - cx[0]) * dw * scale for v in cx]
    ys = [base_y + (v - cy[0]) * dh * scale for v in cy]
    kx = _keyframes(times, xs, target, POSITION_TOLERANCE, -2.0, 2.0)
    ky = _keyframes(times, ys, target, POSITION_TOLERANCE, -2.0, 2.0)
    if not kx:
        raise VeditError("tracking.outside", "El clip de destino no coincide en el tiempo con la trayectoria.")
    return [
        {"op": "clip.automation.set", "clip_id": target["id"], "param": "x", "points": kx},
        {"op": "clip.automation.set", "clip_id": target["id"], "param": "y", "points": ky},
    ]


__all__ = ["follow_edits", "sample_times", "simplify", "smooth"]
