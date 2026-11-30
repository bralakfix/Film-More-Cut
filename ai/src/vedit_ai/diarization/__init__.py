"""Diarización de hablantes (Fase 9b): sherpa-onnx con pyannote 3.0 y CAM++. Local, sin red."""

from .sherpa import (
    DEFAULT_THRESHOLD,
    MAX_SPEAKERS,
    MIN_SHARE,
    Turn,
    decode,
    diarize,
    merge,
    prune_minor,
    relabel_by_talk_time,
)

__all__ = [
    "DEFAULT_THRESHOLD",
    "MAX_SPEAKERS",
    "MIN_SHARE",
    "Turn",
    "decode",
    "diarize",
    "merge",
    "prune_minor",
    "relabel_by_talk_time",
]
