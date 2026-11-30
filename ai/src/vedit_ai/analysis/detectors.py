"""Detectores deterministas de muletillas, repeticiones y falsos arranques (español de México).

Trabajan solo sobre la transcripción: no deciden nada por su cuenta. Cada hallazgo es un `Candidate` con una confianza
calculada a partir de pistas medibles (puntuación, pausas, duración, palabras dudosas). Los casos ambiguos quedan con
confianza intermedia: es el modelo de lenguaje (si hay uno) o la persona quien los resuelve.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from vedit_core import timebase as tb

from .config import AnalysisConfig
from .transcript import Transcript

F = tb.FLICKS_PER_SECOND

PURE_FILLER = re.compile(r"^(e+h+m*|e{3,}|e+m+|h?m{2,}|hm+|u+h+m*|u+m+|a+h{2,}|e+h+e*)$")
SOFT_FILLER = re.compile(r"^(a+h+)$")  # «ah» puede ser una interjección real
ESTE = re.compile(r"^es?te{1,}$")
TAG_WORDS = {"no", "verdad", "cierto", "si", "ves", "eh", "vdd", "entiendes", "sabes"}

# Palabras que se repiten a propósito con frecuencia («muy muy», «no no», «poco a poco»…).
EMPHATIC = {
    "muy",
    "no",
    "si",
    "ya",
    "poco",
    "bien",
    "mas",
    "tan",
    "ja",
    "jaja",
    "dia",
    "uno",
    "dos",
    "tres",
    "cada",
    "mucho",
}
# Palabras funcionales cortas: repetirlas casi siempre es un tropiezo («el el», «que que»).
STUTTER = {
    "el",
    "la",
    "los",
    "las",
    "un",
    "una",
    "de",
    "del",
    "que",
    "y",
    "a",
    "en",
    "se",
    "es",
    "lo",
    "con",
    "por",
    "para",
    "mi",
    "tu",
    "su",
    "al",
}

MAX_ABANDONED = 8
MAX_RESTART_SPAN_S = 6.0


@dataclass
class Candidate:
    category: str  # filler | repetition | false_start
    kind: str
    first: int  # índice de la primera palabra a quitar
    last: int  # índice de la última (incluida)
    confidence: float
    reason: str
    notes: list[str] = field(default_factory=list)

    @property
    def span(self) -> range:
        return range(self.first, self.last + 1)


def _clamp(x: float) -> float:
    return max(0.0, min(0.99, x))


def _penalize_uncertain(tr: Transcript, c: Candidate) -> Candidate:
    if any(tr.words[i].uncertain for i in c.span):
        c.confidence = _clamp(c.confidence - 0.15)
        c.notes.append("El modelo de voz dudó de alguna de estas palabras.")
    return c


def _seconds(flicks: int) -> float:
    return flicks / F


def _pause_after(tr: Transcript, i: int) -> bool:
    return tr.gap_after(i) >= 0.2 * F


def find_fillers(tr: Transcript, cfg: AnalysisConfig) -> list[Candidate]:
    out: list[Candidate] = []
    words = tr.words
    n = len(words)
    i = 0
    while i < n:
        w = words[i]
        nxt = words[i + 1] if i + 1 < n else None
        prev_ends = i == 0 or bool(words[i - 1].punct) or tr.gap_before(i) >= 0.25 * F
        cand: Candidate | None = None

        if PURE_FILLER.match(w.norm):
            cand = Candidate("filler", "vacilación", i, i, 0.92, f"Vacilación «{w.text.strip(',.…')}» sin contenido.")
        elif SOFT_FILLER.match(w.norm):
            conf = 0.7 if w.punct == "" and _pause_after(tr, i) else 0.45
            cand = Candidate(
                "filler", "ah", i, i, conf, f"«{w.text.strip(',.…')}» puede ser una vacilación o una interjección."
            )
        elif ESTE.match(w.norm):
            score = 0
            if w.punct in (",", "…", "..."):
                score += 2
            if w.punct == "." and prev_ends:
                score += 2  # «Este.» suelto, entre dos pausas: no es un demostrativo
            if _pause_after(tr, i):
                score += 2
            if w.duration >= 0.4 * F or w.norm.count("e") > 2:
                score += 1
            if prev_ends and nxt is not None and nxt.norm in ("pues", "bueno", "o", "eh", "este"):
                score += 1
            if score >= 1:
                conf = 0.85 if score >= 3 else 0.75 if score == 2 else 0.5
                cand = Candidate(
                    "filler",
                    "este",
                    i,
                    i,
                    conf,
                    "«Este» como muletilla (seguido de pausa o coma)"
                    if score >= 2
                    else "«Este» podría ser muletilla o demostrativo",
                )
        elif w.norm == "o" and nxt is not None and nxt.norm == "sea":
            conf = 0.5
            if nxt.punct == ",":
                conf += 0.3
            if _pause_after(tr, i + 1):
                conf += 0.15
            if conf >= 0.8:
                reason = "«O sea» como muletilla (seguido de coma o pausa)"
            else:
                reason = "«O sea» puede ser un conector con sentido"
            cand = Candidate("filler", "o sea", i, i + 1, _clamp(conf), reason)
            i += 1
        elif w.norm == "pues" and (w.punct == "," or _pause_after(tr, i)):
            cand = Candidate(
                "filler", "pues", i, i, 0.55, "«Pues» al inicio o seguido de pausa; a veces es parte del discurso"
            )
        elif w.norm == "bueno" and prev_ends and (w.punct == "," or _pause_after(tr, i)):
            cand = Candidate(
                "filler", "bueno", i, i, 0.5, "«Bueno» como arranque de frase; a veces es parte del discurso"
            )
        elif w.text.strip().endswith("?") and w.norm in TAG_WORDS and i > 0 and words[i - 1].punct == ",":
            cand = Candidate("filler", "coletilla", i, i, 0.5, f"Coletilla «{w.text.strip()}» al final de la frase")

        if cand is not None and cand.kind in cfg.keep_fillers:
            cand = None  # la memoria dice que esta muletilla se conserva
        if cand is not None and cand.confidence >= cfg.min_confidence:
            out.append(_penalize_uncertain(tr, cand))
        i += 1
    return out


def find_restarts(tr: Transcript, cfg: AnalysisConfig) -> list[Candidate]:
    """Repeticiones inmediatas («el el») y falsos arranques («hoy vamos a ver… hoy vamos a ver cómo…»).

    Si una pasada de `k` palabras empieza igual que lo que sigue, se propone quitar la primera (el intento fallido)
    y conservar la última (la versión definitiva)."""
    out: list[Candidate] = []
    words = tr.words
    n = len(words)
    i = 0
    while i < n - 1:
        found: Candidate | None = None
        for k in range(1, MAX_ABANDONED + 1):
            j = i + k
            if j >= n:
                break
            if _seconds(words[j].start - words[i].start) > MAX_RESTART_SPAN_S:
                break
            limit = min(k, 6, n - j)
            m = 0
            while m < limit and words[i + m].norm and words[i + m].norm == words[j + m].norm:
                m += 1
            if m == 0 or (k >= 2 and m < 2):
                continue
            last_abandoned = words[j - 1]
            gap = tr.gap_before(j)
            hesitation = gap >= 0.12 * F
            starts_clause = i == 0 or bool(words[i - 1].punct) or tr.gap_before(i) >= 0.25 * F
            finished = last_abandoned.ends_sentence
            if k >= 2 and finished and not starts_clause:
                continue  # el final de una frase completa que otra frase repite al empezar no es un tropiezo
            if any(w.ends_sentence for w in words[i : j - 1]):
                continue  # abarca más de una frase: no es un intento abandonado
            if k == 1:
                norm = words[i].norm
                conf = 0.9 if norm in STUTTER else 0.4 if norm in EMPHATIC else 0.8
                if last_abandoned.punct == ",":
                    conf -= 0.25  # «no, no»: énfasis deliberado
                kind, category = "repetición", "repetition"
                reason = f"La palabra «{last_abandoned.text.strip(',.')}» se repite seguida"
            else:
                if m == k:
                    category, kind = "repetition", "repetición"
                    reason = f"Se repite seguido «{tr.text(i, j - 1)}»"
                else:
                    category, kind = "false_start", "falso arranque"
                    reason = f"Falso arranque: «{tr.text(i, j - 1)}» se reinicia como «{tr.text(j, j + m - 1)}…»"
                conf = 0.8 if m >= 3 else 0.62
                if m == 2 and not hesitation and category != "repetition":
                    continue  # dos palabras iguales sin vacilación suelen ser una frase normal («en la casa… en la calle»)
                if finished and k >= 4:
                    conf -= 0.1  # repetir una frase entera puede ser intencional (énfasis)
            if hesitation:
                conf += 0.05
            if conf < cfg.min_confidence:
                continue
            found = Candidate(category, kind, i, j - 1, _clamp(conf), reason)
            break
        if found is not None:
            out.append(_penalize_uncertain(tr, found))
            i = found.last + 1
        else:
            i += 1
    return out


PRIORITY = {"false_start": 0, "repetition": 1, "filler": 2}


def resolve_overlaps(cands: list[Candidate]) -> list[Candidate]:
    """Quita los hallazgos que se solapan: manda el de mayor prioridad (falso arranque > repetición > muletilla)."""
    chosen: list[Candidate] = []
    taken: set[int] = set()
    for c in sorted(cands, key=lambda c: (PRIORITY[c.category], -c.confidence, c.first)):
        if taken.isdisjoint(c.span):
            chosen.append(c)
            taken.update(c.span)
    return sorted(chosen, key=lambda c: c.first)


def merge_adjacent(tr: Transcript, cands: list[Candidate]) -> list[Candidate]:
    """Junta muletillas contiguas («eh, este, o sea») en un solo cambio si entre ellas no hay una pausa apreciable."""
    out: list[Candidate] = []
    for c in cands:
        prev = out[-1] if out else None
        if (
            prev
            and prev.category == c.category == "filler"
            and c.first == prev.last + 1
            and tr.gap_before(c.first) <= 0.15 * F
        ):
            prev.last = c.last
            prev.confidence = round((prev.confidence + c.confidence) / 2, 3)
            prev.kind = f"{prev.kind} + {c.kind}"
            prev.reason = f"Muletillas seguidas: «{tr.text(prev.first, prev.last)}»"
            prev.notes += c.notes
        else:
            out.append(c)
    return out


def detect_word_candidates(tr: Transcript, cfg: AnalysisConfig) -> list[Candidate]:
    cands: list[Candidate] = []
    if cfg.fillers:
        cands += find_fillers(tr, cfg)
    if cfg.repetitions or cfg.false_starts:
        for c in find_restarts(tr, cfg):
            if (c.category == "repetition" and cfg.repetitions) or (c.category == "false_start" and cfg.false_starts):
                cands.append(c)
    # Nada que dependa de tiempos o texto que parecen un error del modelo de voz (bucles, palabras de milisegundos).
    cands = [c for c in cands if tr.suspect.isdisjoint(c.span)]
    return merge_adjacent(tr, resolve_overlaps(cands))
