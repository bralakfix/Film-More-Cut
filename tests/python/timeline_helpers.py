"""Ayudantes de prueba: proyectos con medios reales y medición de sincronía/pixeles en archivos exportados."""

from __future__ import annotations

import json
import subprocess
import uuid
from pathlib import Path

import numpy as np

from vedit_core import timebase as tb
from vedit_core.jsonpatch import apply_patch
from vedit_engine.media import ffmpeg
from vedit_engine.media.probe import fingerprint, probe
from vedit_engine.timeline import apply_edit

SEC = tb.FLICKS_PER_SECOND


def make_doc(media_files: dict[str, Path], names: list[str]) -> tuple[dict, dict[str, str]]:
    """Documento de proyecto con los medios reales indicados. Devuelve (doc, nombre → id de medio)."""
    media, ids = [], {}
    for name in names:
        info = probe(media_files[name])
        mid = uuid.uuid4().hex[:12]
        ids[name] = mid
        entry = {
            "id": mid,
            "path": str(media_files[name]),
            "kind": info["kind"],
            "fingerprint": fingerprint(media_files[name]),
            "probe": info,
            "origin": "user",
        }
        if info["duration"] is not None:
            entry["duration"] = info["duration"]
        media.append(entry)
    doc = {
        "schema_version": 4,
        "id": "test",
        "name": "Prueba",
        "created_at": "2026-10-20T00:00:00+00:00",
        "settings": {"width": 1920, "height": 1080, "fps": {"num": 30, "den": 1}, "sample_rate": 48000},
        "media": media,
        "timeline": {"tracks": []},
        "captions": [],
    }
    return doc, ids


def edit(doc: dict, **e) -> tuple[dict, dict]:
    """Aplica una edición y devuelve (nuevo_doc, info)."""
    result = apply_edit(doc, e)
    new, _ = apply_patch(doc, result.patch)
    return new, result.info


# ---- Medición sobre archivos exportados -------------------------------------------------------------


def stream_info(path: Path) -> dict:
    out = ffmpeg.run(
        [ffmpeg.find_ffmpeg().ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path]
    ).stdout
    return json.loads(out)


def _raw(args: list, timeout: float = 120) -> bytes:
    proc = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", *map(str, args)],
        capture_output=True,
        timeout=timeout,
        check=True,
    )
    return proc.stdout


def flash_times(path: Path, fps: float, start_time: float = 0.0) -> list[float]:
    """Instantes (s) en que el video pasa de oscuro a claro (flancos de subida)."""
    raw = _raw(["-i", path, "-an", "-vf", "scale=16:12,format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"])
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 12 * 16).mean(axis=1)
    bright = frames > 128
    edges = np.flatnonzero(bright & ~np.concatenate(([False], bright[:-1])))
    return [start_time + i / fps for i in edges]


def beep_times(path: Path, start_time: float = 0.0, sr: int = 48000, min_gap: float = 0.4) -> list[float]:
    """Instantes (s) en que el audio pasa de silencio a pitido (primer cruce del umbral tras ≥ 0,4 s de silencio)."""
    raw = _raw(["-i", path, "-vn", "-ac", "1", "-ar", sr, "-f", "s16le", "-"])
    samples = np.abs(np.frombuffer(raw, dtype="<i2").astype(np.int32))
    loud = np.flatnonzero(samples > 1500)
    onsets, last = [], -(10**9)
    for i in loud:
        if i - last > min_gap * sr:
            onsets.append(start_time + i / sr)
        last = i
    return onsets


def rms_db(path: Path, sr: int = 48000) -> float:
    raw = _raw(["-i", path, "-vn", "-ac", "1", "-ar", sr, "-f", "s16le", "-"])
    s = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768
    loud = s[np.abs(s) > 0.003]  # solo los pitidos, no el silencio
    return float(20 * np.log10(np.sqrt(np.mean(loud**2)))) if loud.size else -120.0


def pixel(path: Path, t: float, x: float, y: float) -> int:
    """Luminancia (0-255) del píxel en (x, y) (fracciones del ancho/alto) en el instante t."""
    raw = _raw(["-ss", t, "-i", path, "-frames:v", "1", "-vf", "format=gray", "-f", "rawvideo", "-"])
    info = next(s for s in stream_info(path)["streams"] if s["codec_type"] == "video")
    w, h = info["width"], info["height"]
    img = np.frombuffer(raw, dtype=np.uint8).reshape(h, w)
    return int(img[min(h - 1, int(y * h)), min(w - 1, int(x * w))])


def region_mean(path: Path, t: float, x0: float, y0: float, x1: float, y1: float) -> float:
    """Luma media (Y de 16 a 235; el negro es 16) de una región, en fracciones del cuadro."""
    raw = _raw(["-ss", t, "-i", path, "-frames:v", "1", "-vf", "format=gray", "-f", "rawvideo", "-"])
    info = next(s for s in stream_info(path)["streams"] if s["codec_type"] == "video")
    w, h = info["width"], info["height"]
    img = np.frombuffer(raw, dtype=np.uint8).reshape(h, w)
    return float(
        img[int(y0 * h) : max(int(y1 * h), int(y0 * h) + 1), int(x0 * w) : max(int(x1 * w), int(x0 * w) + 1)].mean()
    )


def count_pixels(path: Path, t: float, predicate, region=(0.0, 0.0, 1.0, 1.0)) -> int:
    """Cuenta píxeles RGB de una región (fracciones del cuadro) que cumplen `predicate(r, g, b)` (arrays de numpy)."""
    raw = _raw(["-ss", t, "-i", path, "-frames:v", "1", "-vf", "format=rgb24", "-f", "rawvideo", "-"])
    info = next(s for s in stream_info(path)["streams"] if s["codec_type"] == "video")
    w, h = info["width"], info["height"]
    img = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3)
    x0, y0, x1, y1 = region
    sub = img[int(y0 * h) : int(y1 * h), int(x0 * w) : int(x1 * w)].astype(int)
    return int(np.count_nonzero(predicate(sub[..., 0], sub[..., 1], sub[..., 2])))


def stream_start(path: Path, kind: str) -> float:
    s = next(s for s in stream_info(path)["streams"] if s["codec_type"] == kind)
    return float(s.get("start_time") or 0)
