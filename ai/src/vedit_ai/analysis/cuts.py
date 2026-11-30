"""Puntos de corte: se eligen sobre la rejilla de fotogramas y siempre en un hueco entre palabras (nunca dentro de una
palabra que se conserva)."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from fractions import Fraction

from vedit_core import timebase as tb

from .transcript import Transcript

F = tb.FLICKS_PER_SECOND


class FrameGrid:
    def __init__(self, rate: Fraction):
        self.rate = Fraction(rate)

    @property
    def frame(self) -> int:
        return round(tb.frame_duration(self.rate))

    def floor(self, flicks: int) -> int:
        return tb.frames_to_flicks(tb.flicks_to_frames(max(0, flicks), self.rate), self.rate)

    def ceil(self, flicks: int) -> int:
        f = self.floor(flicks)
        return f if f >= flicks else tb.frames_to_flicks(tb.flicks_to_frames(flicks, self.rate) + 1, self.rate)


SLACK = F // 6  # ~170 ms: los tiempos por palabra de Whisper se desvían hasta esto respecto al audio real
MARGIN = F // 33  # ~30 ms dentro del silencio, lejos del borde de la voz
MIN_ZONE = F // 16  # una zona de silencio útil dura al menos ~60 ms
MAJORITY = 0.5  # parte mínima de una palabra que debe cubrir su corte (la misma que `planner.validate.MAJORITY`)


def _zone_end_before(
    zones: list[tuple[int, int]], limit: int, starts_before: int | None = None
) -> tuple[int, int] | None:
    """Última zona de silencio (útil) que termina como mucho en `limit`. Con `starts_before`, solo las que empiezan antes
    de ese instante (la zona anterior a una palabra no puede empezar después de ella: con palabras muy cortas el margen
    de `limit` podía hacer elegir la zona de DESPUÉS)."""
    k = bisect_right([z[1] for z in zones], limit)
    for s, e in reversed(zones[:k]):
        if e - s >= MIN_ZONE and (starts_before is None or s < starts_before):
            return s, e
    return None


def _zone_start_after(
    zones: list[tuple[int, int]], limit: int, ends_after: int | None = None
) -> tuple[int, int] | None:
    """Primera zona de silencio (útil) que empieza a partir de `limit`. Con `ends_after`, solo las que terminan después
    de ese instante (con palabras muy cortas y cerca del inicio, `limit` quedaba antes de la palabra y se elegía la zona
    que la precede, dejando el corte fuera de la palabra que se quiere quitar)."""
    k = bisect_left([z[0] for z in zones], limit)
    for s, e in zones[k:]:
        if e - s >= MIN_ZONE and (ends_after is None or e > ends_after):
            return s, e
    return None


def word_range(
    tr: Transcript, first: int, last: int, grid: FrameGrid, silences: list[tuple[int, int]] | None = None
) -> tuple[int, int] | None:
    """Rango [inicio, fin) que quita las palabras `first..last` y nada más.

    Sin audio de referencia: el inicio es el fotograma anterior a la primera palabra, siempre que no entre en la palabra
    previa; si el hueco es más estrecho que un fotograma, se toma el primer fotograma posterior al final de la palabra
    previa (queda como mucho un resto de menos de un fotograma de la propia muletilla). Igual para el final.

    Con zonas de silencio del audio: los bordes se llevan al silencio real más cercano (a ±170 ms de lo que dice la
    transcripción), porque los tiempos de Whisper por palabra son aproximados y cortar donde dicen puede dejar un
    pedazo de sílaba."""
    lo, _hi = tr.window_before(first)
    start = grid.floor(tr.words[first].start)
    lo2, hi2 = tr.window_after(last)
    end = grid.ceil(tr.words[last].end)
    if silences:
        zone = _zone_end_before(silences, tr.words[first].start + SLACK, tr.words[first].end)
        if zone is not None and zone[1] >= tr.words[first].start - SLACK:
            start = grid.floor(max(zone[0], zone[1] - MARGIN))
        zone = _zone_start_after(silences, tr.words[last].end - SLACK, tr.words[last].start)
        if zone is not None and zone[0] <= tr.words[last].end + SLACK:
            end = grid.ceil(min(zone[1], zone[0] + MARGIN))
    if start < lo:
        start = grid.ceil(lo)
    if end > hi2:
        end = grid.floor(hi2)
    if end - start < grid.frame:
        return None
    # Pegada a otras palabras muy cortas, puede que ningún borde de fotograma quite la palabra sin cortar las vecinas: si
    # el corte deja fuera más de la mitad de una palabra que dura al menos un fotograma, no se propone (la validación del
    # plan exige cubrirla en su mayoría, ver planner/validate.py).
    for w in tr.words[first : last + 1]:
        dur = w.end - w.start
        if dur >= grid.frame and max(0, min(end, w.end) - max(start, w.start)) < MAJORITY * dur:
            return None
    return start, end
