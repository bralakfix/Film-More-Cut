"""Genera una versión alternativa del montaje a partir de lo que se dice (los subtítulos del proyecto).

- «limpia»: solo se quita lo que no aporta (pausas largas, muletillas, repeticiones y falsos arranques, con el nivel «ajustado»
  del análisis de la Fase 4). El mensaje queda completo.
- «corta»: lo anterior y, si todavía dura más que el objetivo, se quitan FRASES enteras empezando por las menos importantes
  (puntuadas por el modelo de lenguaje local si se pide, o por una heurística sin modelo). La primera y la última frase se
  conservan siempre. Si ni así se llega al objetivo, la versión sale lo más corta posible y lo dice.

Nada se aplica al montaje: el resultado es una línea de tiempo nueva (una versión) que se guarda aparte.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction

from vedit_ai.analysis import AnalysisConfig, FrameGrid, Transcript, Word, normalize_word
from vedit_ai.planner import analyze
from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.timeline import apply_edit
from vedit_engine.timeline.mapping import source_ranges_to_timeline
from vedit_engine.timeline.model import timeline_end

from .scoring import heuristic_score, rate_with_llm

F = tb.FLICKS_PER_SECOND
SENTENCE_GAP = F * 9 // 10  # un silencio de ~0,9 s separa frases aunque falte el punto
KEEP_BEAT = F // 4  # lo que se deja de pausa entre frases al quitar una
MIN_SENTENCE_S = 0.4
TOLERANCE = 1.02  # «llegar al objetivo» = quedar a ≤ 2 % por encima


@dataclass
class DroppedSentence:
    text: str
    at: int  # instante (flicks) en el montaje ORIGINAL
    seconds: float
    score: float


@dataclass
class VersionResult:
    tracks: list[dict]
    duration: int
    original: int
    removed: int
    kind: str
    target_s: float | None
    reached: bool
    dropped: list[DroppedSentence] = field(default_factory=list)
    cleanup: dict[str, int] = field(default_factory=dict)
    method: str = "heuristic"
    notes: list[str] = field(default_factory=list)

    def meta(self) -> dict:
        return {
            "target_s": self.target_s, "original_s": round(self.original / F, 2), "removed_s": round(self.removed / F, 2),
            "reached": self.reached, "method": self.method, "cleanup": self.cleanup, "notes": self.notes,
            "dropped": [{"text": d.text, "at_s": round(d.at / F, 2), "seconds": round(d.seconds, 2), "score": round(d.score, 2)} for d in self.dropped],
        }  # fmt: skip


@dataclass
class _Sentence:
    media_id: str
    start: int  # origen (flicks)
    end: int
    next_start: int | None
    words: list[str]
    ranges: list[tuple[int, int]]  # dónde está en el montaje (línea de tiempo)

    @property
    def text(self) -> str:
        return " ".join(self.words)


def transcripts(doc: dict) -> list[Transcript]:
    """Una transcripción por medio con subtítulos (palabras en tiempo de origen)."""
    out = []
    for cset in doc.get("captions") or []:
        words = []
        for seg in cset["segments"]:
            for w in seg["words"]:
                words.append(
                    Word(
                        index=len(words),
                        id=w["id"],
                        text=w["text"],
                        start=w["start"],
                        end=w["end"],
                        norm=normalize_word(w["text"]),
                        probability=w.get("probability", 1.0),
                        uncertain=bool(w.get("uncertain")),
                    )  # fmt: skip
                )
        media = next((m for m in doc["media"] if m["id"] == cset["media_id"]), None)
        if words and media:
            out.append(Transcript(cset["media_id"], media.get("duration") or words[-1].end, words))
    return out


def split_sentences(tr: Transcript) -> list[tuple[int, int, int | None, list[str]]]:
    """Frases como (inicio, fin, inicio de la siguiente, palabras) en tiempo de origen."""
    groups: list[list[Word]] = []
    cur: list[Word] = []
    for i, w in enumerate(tr.words):
        cur.append(w)
        nxt = tr.words[i + 1] if i + 1 < len(tr.words) else None
        if w.ends_sentence or nxt is None or nxt.start - w.end >= SENTENCE_GAP:
            groups.append(cur)
            cur = []
    out = []
    for gi, g in enumerate(groups):
        nxt_start = groups[gi + 1][0].start if gi + 1 < len(groups) else None
        out.append((g[0].start, g[-1].end, nxt_start, [w.text for w in g]))
    return out


def _union(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for s, e in sorted(r for r in ranges if r[1] > r[0]):
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def _total(ranges: list[tuple[int, int]]) -> int:
    return sum(e - s for s, e in _union(ranges))


def _cleanup_ranges(
    doc: dict, trs: list[Transcript], silences: dict[str, list[tuple[int, int]]] | None
) -> tuple[list[tuple[int, int]], dict[str, int]]:
    """Rangos del montaje que el análisis «ajustado» quitaría (sin lo que pide revisión) y cuántos hay de cada tipo."""
    cfg = AnalysisConfig.from_dict({"preset": "tight", "use_llm": False})
    fps = doc["settings"]["fps"]
    grid = FrameGrid(Fraction(fps["num"], fps["den"]))
    ranges: list[tuple[int, int]] = []
    counts: dict[str, int] = {}
    for tr in trs:
        plan = analyze(tr, cfg, grid, silences=(silences or {}).get(tr.media_id), project_id=doc["id"])
        for op in plan["operations"]:
            if op["op"] != "remove_range" or (op.get("params") or {}).get("needs_review"):
                continue
            found = source_ranges_to_timeline(doc, tr.media_id, [(op["source_ref"]["start"], op["source_ref"]["end"])])
            if found:
                ranges += found
                counts[op["category"]] = counts.get(op["category"], 0) + 1
    return _union(ranges), counts


def _sentences(doc: dict, trs: list[Transcript]) -> list[_Sentence]:
    out = []
    for tr in trs:
        for start, end, nxt, words in split_sentences(tr):
            hi = end + max(0, (nxt - end) - KEEP_BEAT) if nxt is not None else end
            ranges = source_ranges_to_timeline(doc, tr.media_id, [(start, hi)])
            if ranges and (end - start) >= int(MIN_SENTENCE_S * F):
                out.append(_Sentence(tr.media_id, start, end, nxt, words, ranges))
    out.sort(key=lambda s: s.ranges[0][0])
    return out


def _apply(doc: dict, ranges: list[tuple[int, int]]) -> dict:
    """El montaje con `ranges` quitados (cerrando huecos en todas las pistas), sobre una copia sin pistas bloqueadas."""
    work = copy.deepcopy(doc)
    for t in work["timeline"]["tracks"]:
        t["locked"] = False
    if not ranges:
        return work
    result = apply_edit(
        work, {"op": "timeline.remove_ranges", "ranges": [{"start": s, "end": e} for s, e in ranges], "ripple": True}
    )
    from vedit_core.jsonpatch import apply_patch

    new, _ = apply_patch(work, result.patch)
    return new


def generate(
    doc: dict,
    kind: str = "short",
    target_s: float | None = None,
    provider=None,
    progress: Callable[[float, str | None], None] = lambda _f, _m=None: None,
    silences: dict[str, list[tuple[int, int]]] | None = None,
) -> VersionResult:
    """Versión «clean» o «short» del montaje (ver el módulo). `provider` es el modelo de lenguaje local (opcional);
    `silences` son los tramos de silencio del audio de cada medio (flicks): sin ellos no se quitan pausas, porque una pausa
    sin confirmar por el audio podría ser habla que la transcripción no captó."""
    if kind not in ("clean", "short"):
        raise VeditError("versions.bad_kind", "La versión debe ser «clean» (limpia) o «short» (corta).")
    if kind == "short" and (target_s is None or target_s < 5):
        raise VeditError(
            "versions.bad_target", "Indica la duración objetivo de la versión corta (al menos 5 segundos)."
        )
    trs = transcripts(doc)
    if not trs:
        raise VeditError(
            "versions.no_transcript", "Primero transcribe el video: las versiones se basan en lo que se dice."
        )
    original = timeline_end(doc)
    if original <= 0:
        raise VeditError("versions.empty", "La línea de tiempo está vacía.")
    progress(0.05, "Buscando pausas, muletillas y repeticiones…")
    cleanup, counts = _cleanup_ranges(doc, trs, silences)
    ranges = list(cleanup)
    dropped: list[DroppedSentence] = []
    notes: list[str] = []
    method = "heuristic"
    reached = True
    if kind == "short":
        goal = int(target_s * F)  # type: ignore[operator]
        removed = _total(ranges)
        if original - removed > goal * TOLERANCE:
            sentences = _sentences(doc, trs)
            if len(sentences) < 3:
                notes.append("Hay muy pocas frases para quitar: la versión no llega al objetivo.")
            scores = [heuristic_score(s.words) for s in sentences]
            if provider is not None and sentences:
                progress(0.2, "Valorando la importancia de cada frase con el modelo local…")
                rated = rate_with_llm(
                    provider, [s.text for s in sentences], lambda f, m=None: progress(0.2 + 0.6 * f, m)
                )
                if any(r is not None for r in rated):
                    method = "llm"
                    scores = [
                        ((r if r is not None else 3.0) - 1) / 4 + 0.05 * h for r, h in zip(rated, scores, strict=True)
                    ]
            protected = {0, len(sentences) - 1}
            order = sorted((i for i in range(len(sentences)) if i not in protected), key=lambda i: (scores[i], i))
            for i in order:
                if original - _total(ranges) <= goal * TOLERANCE:
                    break
                s = sentences[i]
                before = _total(ranges)
                ranges += s.ranges
                gain = _total(ranges) - before
                if gain <= 0:
                    continue
                dropped.append(DroppedSentence(s.text, s.ranges[0][0], gain / F, scores[i]))
            reached = original - _total(ranges) <= goal * TOLERANCE
            if not reached:
                notes.append(
                    "Ni quitando todas las frases menos importantes se llega al objetivo: se dejó lo más corta posible."
                )
    progress(0.9, "Montando la versión…")
    new = _apply(doc, _union(ranges))
    duration = timeline_end(new)
    return VersionResult(
        tracks=new["timeline"]["tracks"], duration=duration, original=original, removed=original - duration, kind=kind,
        target_s=target_s if kind == "short" else None, reached=reached,
        dropped=sorted(dropped, key=lambda d: d.at), cleanup=counts, method=method, notes=notes,
    )  # fmt: skip
