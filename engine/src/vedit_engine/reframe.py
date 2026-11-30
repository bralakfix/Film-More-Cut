"""Reencuadre por caras (Fase 9b): de la posición de una cara a la ventana de zoom del clip.

La cámara virtual es el zoom del clip (`zoom` + keyframes de `focus_x`/`focus_y`): se amplía el cuadro y una ventana del tamaño
del lienzo sigue a la cara. Con el ajuste «contain» la imagen ocupa solo una parte del lienzo (un video horizontal en un
proyecto vertical es una franja), así que el zoom «de relleno» hace que la imagen cubra todo el lienzo y la ventana se desliza
por ella. Los cortes del plano original (la cara salta de sitio) no se suavizan: la cámara salta con ellos en vez de barrer.
"""

from __future__ import annotations

from fractions import Fraction

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from .tracking import _clip_by_id, _media_aspect, simplify, smooth

F = tb.FLICKS_PER_SECOND
CUT_JUMP = 0.22  # salto de la cara (fracción de la imagen) entre dos muestras que se toma por un corte de plano
HOLD_S = 1.5  # huecos más cortos que esto se interpolan; los más largos mantienen la última posición
FOCUS_TOLERANCE = 0.004
OVERSCAN = 1.01  # el zoom de relleno pasa un 1 % del borde: FFmpeg redondea el tamaño de la imagen a pares y dejaría filas negras
MIN_FILL_ZOOM = 1.05
PUNCH_ZOOM = 1.5  # zoom por defecto cuando el clip ya llena el lienzo
MAX_SMOOTH_S = 5.0


def fill_zoom(doc: dict, clip: dict) -> float:
    """Zoom con el que la imagen del clip (ajuste «contain») cubre todo el lienzo."""
    media = next(m for m in doc["media"] if m["id"] == clip["media_id"])
    st = doc["settings"]
    canvas = st["width"] / st["height"]
    src = _media_aspect(media)
    dw, dh = min(1.0, src / canvas), min(1.0, canvas / src)
    return OVERSCAN / min(dw, dh)


def _image_fractions(doc: dict, clip: dict) -> tuple[float, float]:
    media = next(m for m in doc["media"] if m["id"] == clip["media_id"])
    st = doc["settings"]
    canvas = st["width"] / st["height"]
    src = _media_aspect(media)
    return min(1.0, src / canvas), min(1.0, canvas / src)


def _inside(focus: float, extent: float, zoom: float) -> float:
    """Ajusta el foco para que la ventana de zoom no salga de la imagen: la ventana ocupa 1/zoom del lienzo y la imagen
    `extent` de él, centrada. Si la ventana es mayor que la imagen (zoom menor que el de relleno) se centra en ella."""
    half = 0.5 / zoom
    lo, hi = 0.5 - extent / 2 + half, 0.5 + extent / 2 - half
    return 0.5 if lo >= hi else min(hi, max(lo, focus))


def fill_gaps(samples: list[list[float] | None], fps: float) -> list[tuple[float, float]]:
    """Una posición (x, y) por muestra: interpola los huecos cortos y mantiene la última posición en los largos."""
    known = [i for i, s in enumerate(samples) if s is not None]
    if not known:
        raise VeditError("reframe.no_face", "Esa persona no aparece en ninguna muestra del clip.")
    hold = max(1, round(HOLD_S * fps))
    out: list[tuple[float, float]] = []
    for i, s in enumerate(samples):
        if s is not None:
            out.append((s[0], s[1]))
            continue
        before = max((k for k in known if k < i), default=None)
        after = min((k for k in known if k > i), default=None)
        if before is None:
            out.append((samples[after][0], samples[after][1]))  # type: ignore[index]
        elif after is None or after - before > hold:
            out.append((samples[before][0], samples[before][1]))  # type: ignore[index]
        else:
            a, b = samples[before], samples[after]
            u = (i - before) / (after - before)
            out.append((a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u))  # type: ignore[index]
    return out


def segments(path: list[tuple[float, float]]) -> list[tuple[int, int]]:
    """Tramos [a, b) separados por los saltos que parecen cortes de plano."""
    cuts = [0]
    for i in range(1, len(path)):
        if abs(path[i][0] - path[i - 1][0]) > CUT_JUMP or abs(path[i][1] - path[i - 1][1]) > CUT_JUMP:
            cuts.append(i)
    return list(zip(cuts, [*cuts[1:], len(path)], strict=True))


def _keyframes(
    times: list[int], values: list[float], segs: list[tuple[int, int]], clip: dict, lo: float, hi: float
) -> list[dict]:
    """Keyframes {t, v} en tiempo del clip. Al final de cada tramo (salvo el último) el valor se mantiene hasta el siguiente."""
    out: list[dict] = []
    for si, (a, b) in enumerate(segs):
        pts: list[tuple[int, float]] = []
        for t, v in zip(times[a:b], values[a:b], strict=True):
            rel = t - clip["timeline_start"]
            if 0 <= rel <= clip["duration"] and (not pts or rel > pts[-1][0]):
                pts.append((rel, min(hi, max(lo, v))))
        pts = simplify(pts, FOCUS_TOLERANCE)
        for pi, (t, v) in enumerate(pts):
            last_of_cut = pi == len(pts) - 1 and si < len(segs) - 1
            kf = {"t": t, "v": round(v, 5), "ease": "hold" if last_of_cut else "linear"}
            if not out or t > out[-1]["t"]:
                out.append(kf)
    return out


def reframe_edits(
    doc: dict, faces: dict, person: int = 0, smooth_s: float = 1.0, zoom: float | None = None
) -> list[dict]:
    """Ediciones que hacen que la ventana de zoom del clip siga a la cara `person` de `faces`.

    `zoom=None` elige el de relleno (que cubre el lienzo; útil al pasar de horizontal a vertical) o 1,5× si el clip ya llena
    el lienzo."""
    if not 0.0 <= smooth_s <= MAX_SMOOTH_S:
        raise VeditError("reframe.bad_smooth", f"El suavizado debe estar entre 0 y {MAX_SMOOTH_S:g} segundos.")
    people = faces["people"]
    if not 0 <= person < len(people):
        raise VeditError("reframe.bad_person", "Esa persona no existe en el análisis.")
    clip = _clip_by_id(doc, faces["clip_id"])
    params, auto = clip.get("params") or {}, clip.get("automation") or {}
    if (
        params.get("zoom", 1) != 1
        or params.get("scale", 1) != 1
        or any(k in auto for k in ("zoom", "focus_x", "focus_y"))
    ):
        raise VeditError(
            "reframe.not_plain",
            "El clip ya tiene zoom, escala o keyframes de zoom: quítalos y vuelve a reencuadrar.",
        )
    fill = fill_zoom(doc, clip)
    if zoom is None:
        zoom = fill if fill >= MIN_FILL_ZOOM else PUNCH_ZOOM
    if not 1.0 < zoom <= 10.0:
        raise VeditError("reframe.bad_zoom", "El zoom debe estar entre 1,0 y 10×.")
    fps = Fraction(faces["fps"]["num"], faces["fps"]["den"])
    samples = people[person]["samples"]
    path = fill_gaps(samples, float(fps))
    dw, dh = _image_fractions(doc, clip)
    segs = segments(path)
    window = max(1, round(smooth_s * float(fps)))
    window += 1 - window % 2  # ventana impar
    xs: list[float] = []
    ys: list[float] = []
    for a, b in segs:
        xs += smooth([p[0] for p in path[a:b]], window)
        ys += smooth([p[1] for p in path[a:b]], window)
    # De la fracción de la imagen a la del lienzo (la imagen puede ocupar solo una parte).
    fx = [_inside((1 - dw) / 2 + x * dw, dw, zoom) for x in xs]
    fy = [_inside((1 - dh) / 2 + y * dh, dh, zoom) for y in ys]
    times = [faces["t0"] + round(Fraction(i * F) / fps) for i in range(len(path))]
    kx = _keyframes(times, fx, segs, clip, 0.0, 1.0)
    ky = _keyframes(times, fy, segs, clip, 0.0, 1.0)
    if not kx:
        raise VeditError("reframe.outside", "El análisis no cae dentro de este clip.")
    return [
        {"op": "clip.update", "clip_id": clip["id"], "params": {"zoom": round(zoom, 4)}},
        {"op": "clip.automation.set", "clip_id": clip["id"], "param": "focus_x", "points": kx},
        {"op": "clip.automation.set", "clip_id": clip["id"], "param": "focus_y", "points": ky},
    ]


__all__ = ["fill_gaps", "fill_zoom", "reframe_edits", "segments"]
