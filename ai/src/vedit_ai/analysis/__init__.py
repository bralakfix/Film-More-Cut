"""Análisis de la voz del medio: detectores deterministas de pausas, muletillas, repeticiones y falsos arranques (M07)."""

from .config import AnalysisConfig, presets
from .cuts import FrameGrid, word_range
from .detectors import Candidate, detect_word_candidates
from .pauses import PauseCandidate, plan_pauses
from .silence import detect_silences, parse_silencedetect
from .transcript import Transcript, Word, from_asr_result, from_words, normalize_word

__all__ = [
    "AnalysisConfig",
    "Candidate",
    "FrameGrid",
    "PauseCandidate",
    "Transcript",
    "Word",
    "detect_silences",
    "detect_word_candidates",
    "from_asr_result",
    "from_words",
    "normalize_word",
    "parse_silencedetect",
    "plan_pauses",
    "presets",
    "word_range",
]
