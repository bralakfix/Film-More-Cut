"""Modelo de subtítulos (M06): palabras con tiempo de ORIGEN agrupadas en segmentos (cues).

Los tiempos son enteros en flicks, igual que el resto del proyecto. Un subtítulo nunca es «texto dibujado»:
cada palabra conserva el instante del medio donde se dijo, y la proyección sobre el montaje (project.py) decide
cuándo y dónde se muestra después de cortes, movimientos y recortes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

F = tb.FLICKS_PER_SECOND
IdFactory = Callable[[], str]

SENTENCE_END = (".", "?", "!", "…")
SOFT_BREAK = (",", ";", ":")
_TRAILING_QUOTES = "\"'»”)]"
UNCERTAIN_PROBABILITY = 0.5  # por debajo, la palabra se marca como dudosa
LOW_LOGPROB = -1.0
HIGH_NO_SPEECH = 0.6
HIGH_COMPRESSION = 2.4  # relación de compresión del texto de un segmento por encima de la cual parece un bucle

# Frases que Whisper suele inventar sobre silencio o música; solo se descartan si además el modelo dudaba.
HALLUCINATIONS = (
    "amara.org",
    "subtítulos realizados por",
    "subtitulos realizados por",
    "gracias por ver",
    "suscríbete",
    "suscribete",
    "thanks for watching",
    "please subscribe",
    "subtitles by",
    "sous-titres",
)


def caption_error(code: str, message: str, detail: str | None = None) -> VeditError:
    return VeditError(f"captions.{code}", message, detail)


@dataclass(frozen=True)
class SegmentRules:
    """Reglas de segmentación. Todas son ajustables; con `auto_adjust` desactivado se respetan los segmentos de Whisper."""

    max_chars: int = 42  # por línea
    max_lines: int = 2
    max_duration_s: float = 6.0
    min_duration_s: float = 1.0
    pause_split_s: float = 0.7

    @property
    def max_total_chars(self) -> int:
        return self.max_chars * self.max_lines


def ends_sentence(text: str) -> bool:
    return text.rstrip(_TRAILING_QUOTES).endswith(SENTENCE_END)


def ends_soft(text: str) -> bool:
    return text.rstrip(_TRAILING_QUOTES).endswith(SOFT_BREAK)


def join_words(words: list[dict]) -> str:
    return " ".join(w["text"] for w in words)


def segment_start(seg: dict) -> int:
    return seg["words"][0]["start"]


def segment_end(seg: dict) -> int:
    return seg["words"][-1]["end"]


def find_set(doc: dict, set_id: str) -> tuple[int, dict]:
    for i, s in enumerate(doc.get("captions", [])):
        if s["id"] == set_id:
            return i, s
    raise caption_error("unknown_set", "Esos subtítulos no existen.", set_id)


def find_segment(cset: dict, segment_id: str) -> tuple[int, dict]:
    for i, s in enumerate(cset["segments"]):
        if s["id"] == segment_id:
            return i, s
    raise caption_error("unknown_segment", "Ese subtítulo no existe.", segment_id)
