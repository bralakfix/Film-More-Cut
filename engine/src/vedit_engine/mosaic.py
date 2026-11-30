"""Mosaico de caras (Fase 13, sin modelos nuevos): pixelar las caras que detectó YuNet y que se mueven por el clip.

El parámetro del clip `face_mosaic` guarda, por cada tramo en que se ve a una persona, una caja (ancho y alto, en
fracciones de la imagen original) y su recorrido: puntos `[tiempo del MEDIO en flicks, centro x, centro y]`. En tiempo del
medio, no del clip: si luego se recorta, se divide o se mueve el clip, el mosaico sigue cayendo sobre la cara.

Al exportar, la imagen original (antes del encuadre, el zoom y las transformaciones) se pixela entera una vez y, para cada
caja, se recorta el trozo pixelado y se pone encima, moviéndose con la cara y solo mientras se ve (`enable`). En la vista
previa no se ve.
"""

from __future__ import annotations

from fractions import Fraction

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from . import automation

F = tb.FLICKS_PER_SECOND
MARGIN = 1.5  # la caja es la cara × 1,5: cubre pelo, barbilla y el error de la detección
MAX_GAP_S = 1.0  # sin cara durante más tiempo que esto, el tramo se corta (no se pixela lo que hay entre medias)
PAD_S = 0.2  # el mosaico empieza y acaba un poco antes y después de la primera y la última muestra
TOLERANCE = 0.004  # un punto se omite si la recta entre sus vecinos pasa a menos de esto (fracción de la imagen)
MAX_BOXES = 40
BLOCKS_PER_FACE = 8  # bloques del mosaico a lo alto de la cara más grande


def _simplify(points: list[list[float]]) -> list[list[float]]:
    """Quita los puntos que la recta entre sus vecinos ya explica (la expresión de FFmpeg queda corta)."""
    if len(points) <= 2:
        return points
    keep = [points[0]]
    for i in range(1, len(points) - 1):
        a, p, b = keep[-1], points[i], points[i + 1]
        u = (p[0] - a[0]) / (b[0] - a[0]) if b[0] != a[0] else 0
        if max(abs(a[1] + (b[1] - a[1]) * u - p[1]), abs(a[2] + (b[2] - a[2]) * u - p[2])) > TOLERANCE:
            keep.append(p)
    keep.append(points[-1])
    return keep


def mosaic_from_faces(data: dict, clip: dict, people: list[int] | None = None) -> dict:
    """El parámetro `face_mosaic` a partir del análisis de caras de un clip (`vision.faces`), con las personas elegidas
    (todas si es None). Las muestras son de la línea de tiempo desde el principio del clip; se pasan a tiempo del medio."""
    fps = Fraction(data["fps"]["num"], data["fps"]["den"])
    sp = clip.get("speed") or {"num": 1, "den": 1}
    speed = Fraction(sp["num"], sp["den"])
    found = {p["index"]: p for p in data["people"]}
    chosen = list(found) if people is None else people
    if not chosen or any(i not in found for i in chosen):
        raise VeditError("faces.unknown_person", "Elige personas que aparezcan en el análisis de caras.")
    boxes: list[dict] = []
    for i in chosen:
        run: list[tuple[int, list[float]]] = []
        last = None
        for k, s in enumerate(found[i]["samples"]):
            if s is None:
                continue
            if last is not None and (k - last) / fps > MAX_GAP_S and run:
                boxes.append(_box(run, clip, fps, speed))
                run = []
            run.append((k, s))
            last = k
        if run:
            boxes.append(_box(run, clip, fps, speed))
    if not boxes:
        raise VeditError("faces.none", "No hay caras que pixelar en este clip.")
    if len(boxes) > MAX_BOXES:
        raise VeditError("faces.too_many", f"Demasiados tramos con caras ({len(boxes)}): elige menos personas.")
    biggest = max(b["h"] for b in boxes) / MARGIN
    return {"blocks": BLOCKS_PER_FACE, "face_h": round(biggest, 5), "boxes": boxes}


def _box(run: list[tuple[int, list[float]]], clip: dict, fps: Fraction, speed: Fraction) -> dict:
    src = lambda k: clip.get("source_in", 0) + int(Fraction(k) / fps * F * speed)  # noqa: E731
    points = _simplify([[src(k), s[0], s[1]] for k, s in run])
    return {
        "w": round(min(1.0, max(s[2] for _, s in run) * MARGIN), 5),
        "h": round(min(1.0, max(s[3] for _, s in run) * MARGIN), 5),
        "points": [[int(t), round(x, 5), round(y, 5)] for t, x, y in points],
    }


def validate(value: object) -> None:
    def bad() -> VeditError:
        return VeditError("timeline.bad_param", "«face_mosaic» debe ser {blocks, face_h, boxes: [{w, h, points}]}.")

    if not isinstance(value, dict) or set(value) != {"blocks", "face_h", "boxes"}:
        raise bad()
    if not isinstance(value["blocks"], int) or not 2 <= value["blocks"] <= 64:
        raise bad()
    if not isinstance(value["face_h"], int | float) or not 0 < value["face_h"] <= 1:
        raise bad()
    boxes = value["boxes"]
    if not isinstance(boxes, list) or not 1 <= len(boxes) <= MAX_BOXES:
        raise bad()
    for b in boxes:
        if not isinstance(b, dict) or set(b) != {"w", "h", "points"}:
            raise bad()
        if not all(isinstance(b[k], int | float) and 0 < b[k] <= 1 for k in ("w", "h")):
            raise bad()
        pts = b["points"]
        if not isinstance(pts, list) or not pts:
            raise bad()
        prev = -1
        for p in pts:
            ok = isinstance(p, list) and len(p) == 3 and isinstance(p[0], int) and not isinstance(p[0], bool)
            if not ok or p[0] <= prev or not all(isinstance(c, int | float) and 0 <= c <= 1 for c in p[1:]):
                raise bad()
            prev = p[0]


def statements(mosaic: dict, clip: dict, source: str, n: int, height_px: int) -> tuple[list[str], str]:
    """Sentencias del grafo que pixelan las cajas sobre `[source]` (imagen original del clip, con t = segundos desde el
    principio del clip). Devuelve (sentencias, etiqueta de salida)."""
    sp = clip.get("speed") or {"num": 1, "den": 1}
    speed = Fraction(sp["num"], sp["den"])
    local = lambda t: int(Fraction(t - clip.get("source_in", 0)) / speed)  # noqa: E731  (medio → tiempo del clip)
    boxes = mosaic["boxes"]
    block = max(2, round(mosaic["face_h"] * height_px / mosaic["blocks"]))  # `blocks` bloques a lo alto de la cara
    out = [f"[{source}]split=2[fm{n}a][fm{n}b]",
           f"[fm{n}b]pixelize=w={block}:h={block}" + (f",split={len(boxes)}" if len(boxes) > 1 else "")
           + "".join(f"[fp{n}_{j}]" for j in range(len(boxes)))]  # fmt: skip
    last = f"fm{n}a"
    for j, b in enumerate(boxes):
        xs = [{"t": local(p[0]), "v": p[1]} for p in b["points"]]
        ys = [{"t": local(p[0]), "v": p[2]} for p in b["points"]]
        cx, cy = automation.ffmpeg_expr(xs, "t"), automation.ffmpeg_expr(ys, "t")
        lo = max(0.0, xs[0]["t"] / F - PAD_S)
        hi = xs[-1]["t"] / F + PAD_S
        w, h = f"2*trunc(iw*{b['w']:g}/2)", f"2*trunc(ih*{b['h']:g}/2)"
        out.append(f"[fp{n}_{j}]crop=w='{w}':h='{h}':x='clip(iw*({cx})-ow/2,0,iw-ow)':y='clip(ih*({cy})-oh/2,0,ih-oh)'[fq{n}_{j}]")
        out.append(
            f"[{last}][fq{n}_{j}]overlay=x='clip(main_w*({cx})-overlay_w/2,0,main_w-overlay_w)':"
            f"y='clip(main_h*({cy})-overlay_h/2,0,main_h-overlay_h)':eval=frame:enable='between(t,{lo:.4f},{hi:.4f})'"
            f"[fo{n}_{j}]"
        )
        last = f"fo{n}_{j}"
    return out, last


__all__ = ["mosaic_from_faces", "statements", "validate"]
