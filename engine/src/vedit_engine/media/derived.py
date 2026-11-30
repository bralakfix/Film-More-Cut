"""Derivados de un medio: miniaturas, forma de onda y proxy de edición.

Las funciones reciben `progress(fraction)` y `on_process(proc)` para que la cola de trabajos
informe del avance y pueda cancelar matando el proceso de FFmpeg. Escriben en un temporal
y solo publican en la caché si terminan bien.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import numpy as np

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from ..cache import ContentCache, derived_key
from . import ffmpeg

Progress = Callable[[float], None]
OnProcess = Callable[[subprocess.Popen], None]
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

THUMB_PARAMS = {"count": 10, "height": 90, "quality": 5}
WAVEFORM_PARAMS = {"peaks_per_second": 100, "decode_rate": 8000}
PROXY_HEIGHT = 540


def proxy_params(encoder: str, height: int = PROXY_HEIGHT) -> dict:
    return {"height": height, "encoder": encoder, "gop": 12, "audio": "aac-128k"}


def _noop(*_a) -> None:
    pass


def _run_ffmpeg(args: list, duration_flicks: int | None, progress: Progress, on_process: OnProcess) -> None:
    ffmpeg.run_with_progress(args, duration_flicks, progress, on_process)


def _tmp_path(temp_dir: Path, suffix: str) -> Path:
    temp_dir.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(suffix=suffix, dir=temp_dir)
    os.close(fd)
    return Path(name)


def thumbnails(
    source: Path,
    info: dict,
    fp: str,
    cache: ContentCache,
    temp_dir: Path,
    progress: Progress = _noop,
    on_process: OnProcess = _noop,
) -> tuple[Path, dict, bool]:
    """Tira de N miniaturas repartidas por la duración. Devuelve (ruta, metadatos, desde_caché)."""
    p = THUMB_PARAMS
    key = derived_key("thumbs", fp, p, ffmpeg.version())
    v = info["video"] or {}
    w, h = v.get("width") or 16, v.get("height") or 9
    if v.get("rotation") in (90, 270):
        w, h = h, w
    tile_w = max(2, round(p["height"] * w / h / 2) * 2)
    count = 1 if info["kind"] == "image" else p["count"]
    meta = {"count": count, "tile_width": tile_w, "tile_height": p["height"]}
    if hit := cache.get("thumbs", key, ".jpg"):
        progress(1.0)
        return hit, meta, True
    if info["kind"] == "audio":
        raise VeditError("thumbs.no_video", "Un archivo de audio no tiene miniaturas.")

    tmp = _tmp_path(temp_dir, ".jpg")
    try:
        if count == 1:
            vf = f"scale={tile_w}:{p['height']}"
            extra = ["-frames:v", "1"]
        else:
            seconds = info["duration"] / tb.FLICKS_PER_SECOND
            vf = f"fps={count}/{seconds:.6f},scale={tile_w}:{p['height']},tile={count}x1"
            extra = ["-frames:v", "1"]
        _run_ffmpeg(
            ["-i", source, "-an", "-vf", vf, *extra, "-q:v", p["quality"], tmp], info["duration"], progress, on_process
        )
        return cache.commit(tmp, "thumbs", key, ".jpg"), meta, False
    finally:
        tmp.unlink(missing_ok=True)


def waveform(
    source: Path,
    info: dict,
    fp: str,
    cache: ContentCache,
    temp_dir: Path,
    progress: Progress = _noop,
    on_process: OnProcess = _noop,
) -> tuple[Path, bool]:
    """Picos de amplitud (0..1) a 100 por segundo, mezclando a mono. Guardados como JSON."""
    p = WAVEFORM_PARAMS
    key = derived_key("waveform", fp, p, ffmpeg.version())
    if hit := cache.get("waveform", key, ".json"):
        progress(1.0)
        return hit, True
    if not info["audio"]:
        raise VeditError("waveform.no_audio", "El archivo no tiene audio.")

    cmd = [
        str(ffmpeg.find_ffmpeg().ffmpeg),
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(p["decode_rate"]),
        "-f",
        "s16le",
        "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    on_process(proc)
    assert proc.stdout is not None
    bucket = p["decode_rate"] // p["peaks_per_second"]
    expected = (info["duration"] or 0) / tb.FLICKS_PER_SECOND * p["decode_rate"] * 2
    chunks: list[bytes] = []
    read = 0
    while block := proc.stdout.read(1 << 16):
        chunks.append(block)
        read += len(block)
        if expected:
            progress(min(0.99, read / expected))
    if proc.wait() != 0:
        raise VeditError("ffmpeg.failed", "No se pudo decodificar el audio para la forma de onda.")

    samples = np.frombuffer(b"".join(chunks), dtype="<i2")
    usable = len(samples) - len(samples) % bucket
    if usable:
        peaks = np.abs(samples[:usable].astype(np.int32)).reshape(-1, bucket).max(axis=1) / 32768.0
        if len(samples) > usable:
            peaks = np.append(peaks, np.abs(samples[usable:].astype(np.int32)).max() / 32768.0)
    else:
        peaks = np.abs(samples.astype(np.int32)).max(keepdims=True) / 32768.0 if len(samples) else np.zeros(0)

    tmp = _tmp_path(temp_dir, ".json")
    try:
        tmp.write_text(
            json.dumps({"peaks_per_second": p["peaks_per_second"], "peaks": np.round(peaks, 3).tolist()}),
            encoding="utf-8",
        )
        progress(1.0)
        return cache.commit(tmp, "waveform", key, ".json"), False
    finally:
        tmp.unlink(missing_ok=True)


def proxy(
    source: Path,
    info: dict,
    fp: str,
    cache: ContentCache,
    temp_dir: Path,
    encoder: str,
    progress: Progress = _noop,
    on_process: OnProcess = _noop,
    height: int = PROXY_HEIGHT,
) -> tuple[Path, bool]:
    """Proxy de edición reproducible en el visor: H.264 yuv420p de 540p (360p en un equipo básico, ADR-0017) con GOP
    corto (búsqueda rápida) y AAC estéreo; o solo AAC (.m4a) si el origen es audio."""
    params = proxy_params(encoder, height)
    ext = ".m4a" if info["kind"] == "audio" else ".mp4"
    key = derived_key("proxy", fp, params, ffmpeg.version())
    if hit := cache.get("proxy", key, ext):
        progress(1.0)
        return hit, True

    tmp = _tmp_path(temp_dir, ext)
    try:
        args: list = ["-i", source, "-map", "0:v:0?", "-map", "0:a:0?"]
        if info["kind"] == "video":
            height = min(params["height"], (info["video"]["height"] or params["height"]))
            args += ["-vf", f"scale=-2:{height - height % 2},format=yuv420p", "-c:v", encoder, "-g", params["gop"]]
            if encoder == "libx264":
                args += ["-preset", "veryfast", "-crf", "23"]
            elif encoder == "h264_nvenc":
                args += ["-preset", "p4", "-cq", "23", "-bf", "0"]
        args += ["-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", tmp]
        _run_ffmpeg(args, info["duration"], progress, on_process)
        return cache.commit(tmp, "proxy", key, ext), False
    finally:
        tmp.unlink(missing_ok=True)
