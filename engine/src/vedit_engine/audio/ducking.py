"""Ducking: baja la música mientras hay voz. Se calcula como KEYFRAMES de volumen del clip de música (editables, y la
vista previa y la exportación usan la misma envolvente), a partir de los tramos con voz en tiempo de la línea de tiempo."""

from __future__ import annotations

from vedit_core import timebase as tb

F = tb.FLICKS_PER_SECOND
DEFAULTS = {"duck_db": -14.0, "attack_s": 0.25, "release_s": 0.6, "hold_s": 0.5, "lead_s": 0.1}


def merge_spans(spans: list[tuple[int, int]], hold: int) -> list[tuple[int, int]]:
    """Une tramos de voz separados por menos de `hold` (la música no «bombea» entre palabras)."""
    out: list[tuple[int, int]] = []
    for s, e in sorted(spans):
        if e <= s:
            continue
        if out and s - out[-1][1] <= hold:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def duck_points(
    spans: list[tuple[int, int]],
    clip_start: int,
    clip_duration: int,
    *,
    duck_db: float = DEFAULTS["duck_db"],
    attack_s: float = DEFAULTS["attack_s"],
    release_s: float = DEFAULTS["release_s"],
    hold_s: float = DEFAULTS["hold_s"],
    lead_s: float = DEFAULTS["lead_s"],
) -> list[dict]:
    """Keyframes de volumen (dB relativos, tiempo relativo al clip) para un clip de música que empieza en `clip_start`.

    La música empieza a bajar `attack_s` antes de la voz (con `lead_s` de margen), se mantiene baja mientras dura y
    sube en `release_s` después. Devuelve [] si no hay voz bajo el clip."""
    attack, release, hold, lead = (int(x * F) for x in (attack_s, release_s, hold_s, lead_s))
    hold = max(hold, attack + release + lead)  # las rampas de dos tramos seguidos nunca se pisan
    clip_end = clip_start + clip_duration
    local = [
        (max(s, clip_start) - clip_start, min(e, clip_end) - clip_start)
        for s, e in merge_spans(spans, hold)
        if e > clip_start and s < clip_end
    ]
    points: list[dict] = []

    def add(t: int, v: float, ease: str = "ease_in_out") -> None:
        t = max(0, min(clip_duration, t))
        if points and t <= points[-1]["t"]:
            if t == points[-1]["t"]:
                points[-1] = {"t": t, "v": v, "ease": ease}
            return
        points.append({"t": t, "v": v, "ease": ease})

    for s, e in local:
        down_start = s - lead - attack
        if down_start > 0 and (not points or down_start > points[-1]["t"]):
            add(down_start, 0.0)
        add(max(0, s - lead), duck_db)
        add(e, duck_db, "ease_in_out")
        add(e + release, 0.0)
    if points and points[0]["t"] > 0:
        points.insert(0, {"t": 0, "v": 0.0, "ease": "linear"})
    return points
