"""Transcripción lista para analizar: palabras con tiempo de ORIGEN (flicks), texto normalizado y huecos entre palabras."""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass
from fractions import Fraction

from vedit_core import timebase as tb
from vedit_engine.captions.model import F, ends_sentence
from vedit_engine.captions.segment import words_from_transcript

_PLACEHOLDER = "\u0001"


def normalize_word(text: str) -> str:
    """Minúsculas, sin acentos ni puntuación (la ñ se conserva)."""
    text = unicodedata.normalize("NFD", text.lower().replace("ñ", _PLACEHOLDER))
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9\u0001]+", "", text).replace(_PLACEHOLDER, "ñ")


def trailing_punct(text: str) -> str:
    """Puntuación al final de la palabra (sin comillas ni paréntesis de cierre)."""
    m = re.search(r"([.,;:!?…¿¡]+)[\"'»”)\]]*$", text.strip())
    return m.group(1) if m else ""


@dataclass
class Word:
    index: int
    id: str
    text: str
    start: int
    end: int
    norm: str
    probability: float = 1.0
    uncertain: bool = False

    @property
    def duration(self) -> int:
        return self.end - self.start

    @property
    def punct(self) -> str:
        return trailing_punct(self.text)

    @property
    def ends_sentence(self) -> bool:
        return ends_sentence(self.text)


MIN_REAL_WORD = F * 9 // 100  # ~90 ms: una palabra real casi nunca dura menos
MIN_DEGENERATE_RUN = 5  # palabras seguidas más cortas que eso = tiempos sin sentido
LOOP_REPEATS = 4  # la misma secuencia 4+ veces seguidas = bucle del modelo de voz, no habla


def degenerate_words(words: list[Word]) -> set[int]:
    """Índices de palabras de una transcripción en la que no se puede confiar.

    Whisper puede entrar en un bucle («que es lo que es lo…») y repartir las palabras en tramos de ~30 ms sobre voz que
    en realidad es otra cosa. Cortar según esos tiempos dañaría habla real, así que el análisis ignora esos tramos."""
    bad: set[int] = set()
    run: list[int] = []
    for w in words:
        if w.duration < MIN_REAL_WORD:
            run.append(w.index)
            continue
        if len(run) >= MIN_DEGENERATE_RUN:
            bad.update(run)
        run = []
    if len(run) >= MIN_DEGENERATE_RUN:
        bad.update(run)
    norms = [w.norm for w in words]
    for unit in range(1, 5):
        i = 0
        while i + unit * LOOP_REPEATS <= len(words):
            reps = 1
            while norms[i : i + unit] == norms[i + reps * unit : i + (reps + 1) * unit] and norms[i]:
                reps += 1
            if reps >= LOOP_REPEATS:
                bad.update(range(i, i + reps * unit))
                i += reps * unit
            else:
                i += 1
    if bad:  # los vecinos inmediatos tienen tiempos igual de dudosos
        bad.update({j for i in bad for j in (i - 1, i + 1) if 0 <= j < len(words)})
    return bad


class Transcript:
    def __init__(self, media_id: str, duration: int, words: list[Word]):
        self.media_id = media_id
        self.duration = duration
        self.words = words
        self.suspect = degenerate_words(words)

    def suspect_ranges(self) -> list[tuple[int, int]]:
        """Tramos [inicio, fin] (flicks) de la transcripción dudosa, unidos si son contiguos."""
        out: list[tuple[int, int]] = []
        for i in sorted(self.suspect):
            w = self.words[i]
            if out and w.start - out[-1][1] <= F // 2:
                out[-1] = (out[-1][0], max(out[-1][1], w.end))
            else:
                out.append((w.start, w.end))
        return out

    def __len__(self) -> int:
        return len(self.words)

    def gap_before(self, i: int) -> int:
        """Tiempo sin palabras antes de la palabra `i` (desde el inicio del medio para la primera)."""
        return self.words[i].start - (self.words[i - 1].end if i > 0 else 0)

    def gap_after(self, i: int) -> int:
        """Tiempo sin palabras después de la palabra `i` (hasta el final del medio para la última)."""
        nxt = self.words[i + 1].start if i + 1 < len(self.words) else self.duration
        return nxt - self.words[i].end

    def window_before(self, i: int) -> tuple[int, int]:
        """Intervalo donde puede empezar un corte justo antes de la palabra `i` sin entrar en la anterior."""
        return (self.words[i - 1].end if i > 0 else 0, self.words[i].start)

    def window_after(self, i: int) -> tuple[int, int]:
        """Intervalo donde puede acabar un corte justo después de la palabra `i` sin entrar en la siguiente."""
        return (self.words[i].end, self.words[i + 1].start if i + 1 < len(self.words) else self.duration)

    def text(self, first: int, last: int) -> str:
        return " ".join(w.text for w in self.words[first : last + 1])

    def context(self, first: int, last: int, before: int = 12, after: int = 8) -> tuple[str, str]:
        lo, hi = max(0, first - before), min(len(self.words), last + 1 + after)
        return self.text(lo, first - 1) if first > lo else "", self.text(last + 1, hi - 1) if hi > last + 1 else ""


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def from_asr_result(result: dict, media_id: str, duration: int) -> Transcript:
    """Palabras de una transcripción del trabajador de voz (la misma conversión que los subtítulos)."""
    raw, _dropped = words_from_transcript(result, new_id)
    words = [
        Word(
            index=i,
            id=w["id"],
            text=w["text"],
            start=w["start"],
            end=min(w["end"], duration) if duration else w["end"],
            norm=normalize_word(w["text"]),
            probability=w.get("probability", 1.0),
            uncertain=bool(w.get("uncertain")),
        )
        for i, w in enumerate(raw)
    ]
    return Transcript(media_id, duration, words)


def from_words(media_id: str, duration: int, items: list[tuple]) -> Transcript:
    """Atajo para pruebas y herramientas: [(texto, inicio_s, fin_s), ...] o con un cuarto valor `uncertain`."""
    words = []
    for i, item in enumerate(items):
        text, start, end, *rest = item
        words.append(
            Word(
                index=i,
                id=f"w{i}",
                text=text,
                start=tb.seconds_to_flicks(Fraction(str(start))),
                end=tb.seconds_to_flicks(Fraction(str(end))),
                norm=normalize_word(text),
                uncertain=bool(rest and rest[0]),
            )
        )
    return Transcript(media_id, duration, words)


__all__ = ["F", "Transcript", "Word", "from_asr_result", "from_words", "normalize_word", "trailing_punct"]
