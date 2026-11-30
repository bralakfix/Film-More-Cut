"""Pausas: acortar los silencios largos sin eliminar los que dan ritmo o intención.

Reglas:
- Solo se tocan pausas más largas que `min_pause_s`; siempre se deja una pausa natural (más larga entre frases).
- El corte se hace únicamente donde el audio confirma silencio (detección independiente de la transcripción).
- Las pausas tras una pregunta, unos puntos suspensivos o dos puntos se consideran expresivas: confianza baja, a revisión,
  salvo que sean muy largas.
- Las pausas se calculan sobre lo que quedaría tras quitar las muletillas ya propuestas: así «palabra · eh · palabra»
  con silencios a los lados se acorta como una sola pausa.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vedit_core import timebase as tb

from .config import AnalysisConfig
from .cuts import FrameGrid
from .transcript import Transcript

F = tb.FLICKS_PER_SECOND
EDGE_MARGIN = F // 25  # 40 ms: no se corta pegado al borde de una palabra
MIN_PIECE_FRAMES = 2
MIN_OP = F // 5  # 0,2 s: un recorte de pausa más corto que esto no se propone
EDGE_SLACK = F // 4  # el silencio del audio y la transcripción pueden diferir hasta esto en los bordes


@dataclass
class PauseCandidate:
    start: int
    end: int
    confidence: float
    reason: str
    prev_word: int | None  # palabra conservada anterior (None = inicio del medio)
    next_word: int | None  # palabra conservada siguiente (None = final del medio)
    kind: str = "pausa"
    removed_words: list[int] = field(default_factory=list)  # muletillas que la pausa da por quitadas
    notes: list[str] = field(default_factory=list)


def _intersect(a: tuple[int, int], zones: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out = []
    for s, e in zones:
        lo, hi = max(a[0], s), min(a[1], e)
        if hi > lo:
            out.append((lo, hi))
    return out


def _covered(rng: tuple[int, int], zones: list[tuple[int, int]]) -> float:
    """Fracción de `rng` que está dentro de zonas de silencio."""
    length = rng[1] - rng[0]
    return sum(e - s for s, e in _intersect(rng, zones)) / length if length > 0 else 0.0


def _fmt(flicks: int) -> str:
    text = f"{flicks / F:.2f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _carve(pool: list[tuple[int, int]], remove: int, grid: FrameGrid) -> tuple[int, int] | None:
    """Rango de longitud `remove` centrado en el mayor intervalo del `pool`, ajustado a fotogramas hacia dentro."""
    if not pool:
        return None
    s, e = max(pool, key=lambda p: p[1] - p[0])
    s, e = s + EDGE_MARGIN, e - EDGE_MARGIN
    if e - s <= 0:
        return None
    remove = min(remove, e - s)
    mid = (s + e) // 2
    a, b = grid.ceil(mid - remove // 2), grid.floor(mid + remove // 2)
    if b - a < MIN_PIECE_FRAMES * grid.frame:
        return None
    return a, b


def plan_pauses(
    tr: Transcript,
    removed: set[int],
    silences: list[tuple[int, int]] | None,
    cfg: AnalysisConfig,
    grid: FrameGrid,
) -> list[PauseCandidate]:
    """Propuestas de recorte de silencios. `removed`: índices de palabras que se dan por eliminadas."""
    words = tr.words
    if not words:
        return []
    kept = [i for i in range(len(words)) if i not in removed]
    if not kept:
        return []
    confirmed = silences is not None
    out: list[PauseCandidate] = []
    min_pause, keep_pause = int(cfg.min_pause_s * F), int(cfg.keep_pause_s * F)

    def gap_pools(m: int) -> list[tuple[int, int]]:
        gap = (words[m].end, words[m + 1].start)
        if gap[1] - gap[0] <= 0:
            return []
        return _intersect(gap, silences) if confirmed else [gap]

    # --- Entre palabras conservadas ---
    for a, b in zip(kept, kept[1:], strict=False):
        if a in tr.suspect or b in tr.suspect:
            continue  # los tiempos de esas palabras no son de fiar: no se toca la pausa
        span = range(a, b)
        total = sum(max(0, words[m + 1].start - words[m].end) for m in span)
        if total < min_pause:
            continue
        pools = {m: gap_pools(m) for m in span}
        pooled = sum(e - s for ps in pools.values() for s, e in ps)
        if confirmed and pooled < 0.6 * total:
            continue  # el audio no confirma un silencio real (ruido de fondo, respiración, música)
        sentence = words[a].ends_sentence
        keep = int(cfg.sentence_keep_s * F) if sentence else keep_pause
        to_remove = total - keep
        if to_remove < 2 * grid.frame:
            continue
        conf = 0.9
        notes = []
        if sentence:
            conf = 0.7 if total < 1.5 * F else 0.85
            notes.append("Pausa entre frases: se acorta pero se deja un silencio natural.")
        punct = words[a].punct
        if punct.endswith(("?", "…", ":", "...")):
            conf -= 0.35
            if total >= 3 * F:
                conf += 0.25
            notes.append("Pausa tras una pregunta o una frase en suspenso: puede ser intencional.")
        elif punct == "," and total < 1.5 * F:
            conf -= 0.05
        if any(words[i].uncertain for i in (a, b)):
            conf -= 0.1
        removed_between = [i for i in range(a + 1, b) if i in removed]
        for m in span:
            share = to_remove * sum(e - s for s, e in pools[m]) // max(1, pooled)
            if share < MIN_OP:
                continue  # recortes diminutos no valen un cambio que revisar
            rng = _carve(pools[m], share, grid)
            if rng is None:
                continue
            reason = f"Pausa de {_fmt(total)} s; se deja una de {_fmt(keep)} s"
            if removed_between:
                reason += " (sin contar las muletillas que se proponen quitar)"
            out.append(
                PauseCandidate(
                    rng[0],
                    rng[1],
                    round(min(0.99, max(0.0, conf)), 3),
                    reason,
                    a,
                    b,
                    removed_words=removed_between,
                    notes=list(notes),
                )
            )
        if not confirmed:
            for c in out[-len(span) :]:
                c.confidence = max(0.0, c.confidence - 0.2)
                c.notes.append("Sin confirmación del audio: se usan solo los tiempos de la transcripción.")

    # --- Inicio y final del medio ---
    # Los bordes se miden contra la primera y la última palabra originales: así nunca invaden una muletilla propuesta.
    first, last = 0, len(words) - 1
    lead_len = words[first].start
    if confirmed:  # el audio manda sobre los tiempos aproximados de la primera palabra
        z = next((z for z in silences if z[0] <= EDGE_MARGIN), None)
        if z is not None and abs(z[1] - lead_len) <= EDGE_SLACK:
            lead_len = z[1]
    if lead_len >= int(cfg.min_edge_s * F):
        end = grid.floor(lead_len - int(cfg.edge_keep_s * F))
        if end >= 2 * grid.frame and (not confirmed or _covered((0, end), silences) >= 0.8):
            out.append(
                PauseCandidate(
                    0,
                    end,
                    0.8 if confirmed else 0.6,
                    f"Silencio inicial de {_fmt(lead_len)} s; se deja uno de {_fmt(int(cfg.edge_keep_s * F))} s",
                    None,
                    first,
                    kind="inicio",
                )
            )
    tail_start = words[last].end
    if confirmed and tr.duration:
        z = next((z for z in reversed(silences) if z[1] >= tr.duration - EDGE_MARGIN), None)
        if z is not None and abs(z[0] - tail_start) <= EDGE_SLACK:
            tail_start = z[0]
    tail = (tail_start, tr.duration)
    if tr.duration and tail[1] - tail[0] >= int(1.5 * F):
        keep_tail = int(cfg.tail_keep_s * F)
        start = grid.ceil(tail_start + keep_tail)
        end = grid.floor(tr.duration)
        ok = end - start >= 2 * grid.frame
        if ok and confirmed and _covered((start, end), silences) < 0.8:
            ok = False
        if ok:
            out.append(
                PauseCandidate(
                    start,
                    end,
                    0.8 if confirmed else 0.6,
                    f"Silencio final de {_fmt(tail[1] - tail[0])} s; se deja uno de {_fmt(keep_tail)} s",
                    last,
                    None,
                    kind="final",
                )
            )
    return out
