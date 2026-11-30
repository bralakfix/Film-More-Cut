"""Señales de audio sintéticas con propiedades conocidas, para probar mediciones y procesamiento."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 48000


def write_wav(path: Path, samples: np.ndarray, sr: int = SR) -> Path:
    """WAV de 16 bits; `samples` en [-1, 1] con forma (n,) o (n, canales). Lo que exceda se recorta (a propósito)."""
    data = samples if samples.ndim == 2 else samples[:, None]
    pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(pcm.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def voice_like(seconds: float, rms_db: float = -26.0, seed: int = 3) -> np.ndarray:
    """Señal parecida a la voz: armónicos con tono cambiante y sílabas (modulación de 3–5 Hz) con pausas, y poco ruido.
    No es voz, pero es estable y tiene la dinámica de un habla, que es lo que necesitan las mediciones de sonoridad."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    f0 = 110 + 25 * np.sin(2 * np.pi * 0.3 * t)
    phase = 2 * np.pi * np.cumsum(f0) / SR
    tone = sum(np.sin(k * phase) / k for k in range(1, 9))
    syllables = np.clip(np.sin(2 * np.pi * 3.7 * t) + 0.4 * np.sin(2 * np.pi * 0.9 * t), 0, None) ** 0.7
    sig = tone * syllables + 0.01 * rng.standard_normal(n)
    return set_rms(sig, rms_db)


def set_rms(sig: np.ndarray, rms_db: float) -> np.ndarray:
    return sig * (10 ** (rms_db / 20) / np.sqrt(np.mean(sig**2)))


def sine(freq: float, seconds: float, amp: float = 0.5) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return amp * np.sin(2 * np.pi * freq * t)


def white_noise(seconds: float, rms_db: float, seed: int = 11) -> np.ndarray:
    return set_rms(np.random.default_rng(seed).standard_normal(int(seconds * SR)), rms_db)


def stereo(mono: np.ndarray) -> np.ndarray:
    return np.stack([mono, mono], axis=1)
