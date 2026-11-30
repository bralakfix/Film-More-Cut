"""Detección de voz (VAD Silero, el que ya trae faster-whisper: sin descargas ni red) para el ducking de la música."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from vedit_engine.audio import analysis

SR = 16000


def speech_spans(
    path: Path,
    *,
    start_s: float = 0.0,
    duration_s: float | None = None,
    min_silence_ms: int = 300,
    pad_ms: int = 100,
) -> list[tuple[float, float]]:
    """Tramos con voz (segundos, relativos a `start_s`) del audio de un medio."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    audio = analysis.decode_pcm(path, start_s=start_s, duration_s=duration_s, sr=SR, channels=1)[:, 0]
    if len(audio) < SR // 4:
        return []
    chunks = get_speech_timestamps(
        audio.astype(np.float32), VadOptions(min_silence_duration_ms=min_silence_ms, speech_pad_ms=pad_ms)
    )
    return [(c["start"] / SR, c["end"] / SR) for c in chunks]
