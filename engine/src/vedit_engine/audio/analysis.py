"""Mediciones de audio (M11): sonoridad EBU R128, pico real, recortes (clipping), ruido de fondo y zumbido.

Todo se mide sobre los muestreos reales decodificados con FFmpeg (no se confía en metadatos).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

from vedit_core.errors import VeditError

from ..media import ffmpeg

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
CLIP_LEVEL = 0.999  # a partir de aquí una muestra se considera al tope
MIN_CLIP_RUN = 3  # muestras seguidas al tope para contar como recorte (un pico aislado no lo es)


def _range_args(start_s: float, duration_s: float | None) -> list[str]:
    args: list[str] = []
    if start_s:
        args += ["-ss", f"{start_s:.6f}"]
    if duration_s is not None:
        args += ["-t", f"{duration_s:.6f}"]
    return args


def decode_pcm(
    path: Path, *, start_s: float = 0.0, duration_s: float | None = None, sr: int = 48000, channels: int = 2
) -> np.ndarray:
    """Audio decodificado como float32 con forma (muestras, canales)."""
    cmd = [
        str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", *_range_args(start_s, duration_s), "-i", str(path), "-vn",
        "-ac", str(channels), "-ar", str(sr), "-f", "f32le", "-",
    ]  # fmt: skip
    proc = subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)
    if proc.returncode != 0:
        raise VeditError(
            "audio.decode_failed", "No se pudo leer el audio.", proc.stderr.decode("utf-8", "replace")[-200:]
        )
    data = np.frombuffer(proc.stdout, dtype="<f4")
    return data.reshape(-1, channels)


def db(x: float) -> float:
    return 20 * float(np.log10(max(x, 1e-6)))  # el silencio digital se muestra como −120 dB, no como −200


def measure_loudness(path: Path, *, start_s: float = 0.0, duration_s: float | None = None) -> dict:
    """Sonoridad integrada (LUFS), rango de sonoridad (LU) y pico real (dBTP) según EBU R128 (filtro ebur128)."""
    cmd = [
        str(ffmpeg.find_ffmpeg().ffmpeg), "-hide_banner", "-nostats", *_range_args(start_s, duration_s), "-i", str(path),
        "-vn", "-af", "ebur128=peak=true", "-f", "null", "-",
    ]  # fmt: skip
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW
    )
    return parse_ebur128(proc.stderr)


def parse_ebur128(stderr: str) -> dict:
    """Valores del resumen final de `ebur128` (la última aparición de cada campo)."""
    summary = stderr[stderr.rfind("Summary:") :] if "Summary:" in stderr else stderr

    def grab(label: str) -> float | None:
        m = re.search(rf"^\s*{label}:\s*(-?[\d.]+|-inf)", summary, re.MULTILINE)
        if not m or m.group(1) == "-inf":
            return None
        return float(m.group(1))

    return {
        "integrated_lufs": grab("I"),
        "lra": grab("LRA"),
        "true_peak_dbtp": grab("Peak"),
    }


def find_clipping(samples: np.ndarray, sr: int = 48000) -> dict:
    """Recortes: tramos de al menos MIN_CLIP_RUN muestras seguidas al tope en algún canal."""
    if samples.size == 0:
        return {"runs": 0, "clipped_samples": 0, "ratio": 0.0, "spans": []}
    at_top = (np.abs(samples) >= CLIP_LEVEL).any(axis=1)
    edges = np.diff(np.concatenate(([0], at_top.astype(np.int8), [0])))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    keep = (ends - starts) >= MIN_CLIP_RUN
    starts, ends = starts[keep], ends[keep]
    clipped = int((ends - starts).sum())
    spans = [(round(s / sr, 3), round(e / sr, 3)) for s, e in zip(starts[:200], ends[:200], strict=True)]
    return {"runs": int(len(starts)), "clipped_samples": clipped, "ratio": clipped / len(samples), "spans": spans}


def band_level_db(samples: np.ndarray, sr: int, f0: float, half_width: float = 2.0) -> float:
    """Nivel (dBFS, RMS) de la banda [f0 − half_width, f0 + half_width] Hz del audio (mezcla a mono)."""
    mono = samples.mean(axis=1) if samples.ndim == 2 else samples
    n = len(mono)
    if n < sr // 2:
        return -120.0
    spectrum = np.abs(np.fft.rfft(mono * np.hanning(n))) ** 2
    freqs = np.fft.rfftfreq(n, 1 / sr)
    band = (freqs >= f0 - half_width) & (freqs <= f0 + half_width)
    if not band.any():
        return -120.0
    power = spectrum[band].sum() * 2 / (np.hanning(n) ** 2).sum() / n  # potencia media normalizada por ventana
    return 10 * float(np.log10(max(power, 1e-20)))


def noise_floor_db(samples: np.ndarray, sr: int = 48000, window_s: float = 0.1) -> float:
    """Ruido de fondo: nivel RMS (dBFS) del 10 % de ventanas más silenciosas."""
    mono = samples.mean(axis=1) if samples.ndim == 2 else samples
    win = int(sr * window_s)
    if len(mono) < win:
        return db(float(np.sqrt(np.mean(mono**2))) if len(mono) else 0.0)
    frames = mono[: len(mono) // win * win].reshape(-1, win)
    rms = np.sqrt((frames**2).mean(axis=1))
    return db(float(np.percentile(rms, 10)))


def analyze(path: Path, *, start_s: float = 0.0, duration_s: float | None = None) -> dict:
    """Informe de un tramo de audio: sonoridad, picos, recortes, ruido de fondo y niveles de zumbido (50/60 Hz)."""
    samples = decode_pcm(path, start_s=start_s, duration_s=duration_s)
    if len(samples) == 0:
        raise VeditError("audio.empty", "Ese tramo no tiene audio.")
    loud = measure_loudness(path, start_s=start_s, duration_s=duration_s)
    peak = float(np.abs(samples).max())
    clip = find_clipping(samples)
    return {
        **loud,
        "sample_peak_db": round(db(peak), 2),
        "rms_db": round(db(float(np.sqrt(np.mean(samples**2)))), 2),
        "noise_floor_db": round(noise_floor_db(samples), 2),
        "clipping": clip,
        "hum_db": {str(f): round(band_level_db(samples, 48000, f), 2) for f in (50, 60)},
        "duration_s": round(len(samples) / 48000, 3),
    }


def parse_loudnorm_json(stderr: str) -> dict:
    """JSON que `loudnorm=print_format=json` escribe al final de la salida de error (valores como texto)."""
    start, end = stderr.rfind("{"), stderr.rfind("}")
    if start < 0 or end < start:
        raise VeditError("audio.loudnorm_failed", "No se pudo medir la sonoridad del montaje.", stderr[-200:])
    return json.loads(stderr[start : end + 1])
