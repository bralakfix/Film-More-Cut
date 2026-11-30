"""Conversión entre tiempo de la línea de tiempo y tiempo de origen (funciones puras).

Sostienen la explicación de qué cortó la IA, los comentarios que sobreviven a las ediciones y,
más adelante, la proyección de los subtítulos sobre el montaje final.
"""

from __future__ import annotations

from fractions import Fraction

from .model import clip_end


def _speed(clip: dict) -> Fraction:
    s = clip.get("speed") or {"num": 1, "den": 1}
    return Fraction(s["num"], s["den"])


def clip_contains(clip: dict, t: int) -> bool:
    return clip["timeline_start"] <= t < clip_end(clip)


def timeline_to_source(clip: dict, t: int) -> int:
    """Instante del medio que se ve/oye en el instante `t` de la línea de tiempo (dentro del clip)."""
    if not clip_contains(clip, t):
        raise ValueError("El instante está fuera del clip")
    return clip["source_in"] + int((t - clip["timeline_start"]) * _speed(clip))


def source_to_timeline(clip: dict, source_time: int) -> int | None:
    """Instante de la línea de tiempo donde suena/se ve `source_time`, o None si el clip no lo incluye."""
    speed = _speed(clip)
    if speed == 0:
        return None  # fotograma congelado: el origen no avanza
    offset = Fraction(source_time - clip["source_in"]) / speed
    if offset < 0 or offset >= clip["duration"]:
        return None
    return clip["timeline_start"] + int(offset)


def clips_at(doc: dict, t: int) -> list[tuple[dict, dict]]:
    """Clips activos en `t`, como (pista, clip), de la fila superior a la inferior."""
    return [(track, clip) for track in doc["timeline"]["tracks"] for clip in track["clips"] if clip_contains(clip, t)]


def locate_source(doc: dict, media_id: str, source_time: int) -> list[tuple[dict, int]]:
    """Todos los lugares de la línea de tiempo donde se usa ese instante del medio."""
    found = []
    for track in doc["timeline"]["tracks"]:
        for clip in track["clips"]:
            if clip.get("media_id") == media_id:
                t = source_to_timeline(clip, source_time)
                if t is not None:
                    found.append((clip, t))
    return found


def source_ranges_to_timeline(doc: dict, media_id: str, ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Rangos de la línea de tiempo que ocupan los rangos de origen dados, en todos los clips que usan ese medio.

    Un rango de origen se recorta a lo que cada clip realmente muestra; lo que no está en el montaje se ignora.
    Devuelve rangos ordenados y sin solapes."""
    out: list[tuple[int, int]] = []
    for track in doc["timeline"]["tracks"]:
        for clip in track["clips"]:
            if clip.get("media_id") != media_id:
                continue
            speed = _speed(clip)
            if speed == 0:
                continue
            src_end = clip["source_in"] + int(clip["duration"] * speed)
            for s, e in ranges:
                lo, hi = max(s, clip["source_in"]), min(e, src_end)
                if hi <= lo:
                    continue
                out.append(
                    (
                        clip["timeline_start"] + int(Fraction(lo - clip["source_in"]) / speed),
                        clip["timeline_start"] + int(Fraction(hi - clip["source_in"]) / speed),
                    )
                )
    out.sort()
    merged: list[tuple[int, int]] = []
    for s, e in out:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def removed_ranges(doc: dict, media_id: str) -> list[tuple[int, int]]:
    """Rangos del medio (tiempo de origen) que NO aparecen en el montaje. Base de «qué eliminó y por qué»."""
    used = sorted(
        (c["source_in"], c["source_in"] + int(c["duration"] * _speed(c)))
        for track in doc["timeline"]["tracks"]
        for c in track["clips"]
        if c.get("media_id") == media_id
    )
    media = next((m for m in doc["media"] if m["id"] == media_id), None)
    total = media.get("duration", 0) if media else 0
    gaps, cursor = [], 0
    for start, end in used:
        if start > cursor:
            gaps.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < total:
        gaps.append((cursor, total))
    return gaps
