"""Tamaño estimado de una exportación antes de hacerla (exportación E1).

- Con la tasa de bits fijada (vídeo con «Fijar la tasa de bits», audio con pérdida, WAV) basta una cuenta.
- Con calidad constante (CRF/CQ), GIF o FLAC el tamaño depende de lo que haya en la imagen o en el sonido: se exportan de
  verdad unas muestras cortas del propio montaje, con los mismos ajustes, y se extrapola. Sigue siendo una estimación: si
  el contenido cambia mucho fuera de las muestras, el archivo real puede salirse del margen.
"""

from __future__ import annotations

import shutil
import uuid
from dataclasses import replace
from pathlib import Path

from vedit_core import timebase as tb

from ..timeline.model import Grid
from .excerpt import build_excerpt_plan
from .plan import RenderPlan
from .profiles import ExportSettings
from .runner import OnProcess, Progress, run_export

F = tb.FLICKS_PER_SECOND
SAMPLE_S = 2.0
SAMPLES = 3
BITRATE_MARGIN = 0.1  # el codificador se ajusta a la tasa pedida en promedio, no fotograma a fotograma
SAMPLE_MARGIN = 0.2  # sobre la muestra más ligera y la más pesada
WAV_HEADER, WAV_HEADER_MAX = 78, 4096  # cabecera RIFF que escribe FFmpeg (con su etiqueta) y holgura para metadatos


def bitrate_estimate(plan: RenderPlan) -> dict | None:
    """Tamaño por cuenta (duración × tasa de bits) o None si depende del contenido y hay que medir muestras."""
    s = plan.settings
    seconds = plan.duration_flicks / F
    audio_kbps = 0.0
    if plan.has_audio:
        if s.audio_codec == "pcm_s16le":
            audio_kbps = plan.output_sample_rate * plan.settings.audio_channels * 16 / 1000  # PCM de 16 bits
        elif s.audio_codec == "flac":
            return None
        else:
            audio_kbps = s.audio_bitrate_kbps
    video_kbps = 0.0
    if plan.has_video:
        if not s.bitrate_kbps or s.container == "gif":
            return None
        video_kbps = s.bitrate_kbps
    size = round(seconds * (video_kbps + audio_kbps) * 1000 / 8)
    if not plan.has_video and s.audio_codec == "pcm_s16le":  # WAV: los datos más la cabecera (78 bytes con FFmpeg 8.1)
        return {"method": "bitrate", "bytes": size + WAV_HEADER, "low": size, "high": size + WAV_HEADER_MAX,
                "duration_s": round(seconds, 3)}  # fmt: skip
    return {
        "method": "bitrate",
        "bytes": size,
        "low": round(size * (1 - BITRATE_MARGIN)),
        "high": round(size * (1 + BITRATE_MARGIN)),
        "duration_s": round(seconds, 3),
    }


def sample_windows(doc: dict, start: int, end: int) -> list[tuple[int, int]]:
    """Tramos a medir: el tramo entero si es corto; si no, `SAMPLES` muestras repartidas (principio, medio y final)."""
    grid = Grid.of(doc)
    length = round(SAMPLE_S * F)
    if end - start <= SAMPLES * length * 1.5:
        return [(start, end)]
    out = []
    for k in range(SAMPLES):
        center = start + (end - start) * (2 * k + 1) // (2 * SAMPLES)
        a = grid.snap(center - length // 2)
        out.append((a, a + grid.snap(length)))
    return out


def sample_estimate(
    doc: dict,
    settings: ExportSettings,
    start: int,
    end: int,
    temp_dir: Path,
    progress: Progress = lambda _f: None,
    on_process: OnProcess = lambda _p: None,
    *,
    fonts_dir: Path | None = None,
    scene_cache: Path | None = None,
    scene_runner=None,
    media_paths: dict[str, Path] | None = None,
) -> dict:
    """Exporta las muestras (verificadas como cualquier exportación), las borra y extrapola su tasa a [start, end).

    Las muestras no llevan subtítulos, capítulos ni normalización de sonoridad: casi no cambian el tamaño y una muestra
    sin subtítulos dentro fallaría."""
    sample_settings = replace(settings, subtitles="none", sidecars=(), chapters=False, loudness_lufs=None, segments="off")
    windows = sample_windows(doc, start, end)
    out_dir = temp_dir / f"estimacion-{uuid.uuid4().hex[:8]}"
    rates: list[float] = []
    total_bytes, total_s = 0, 0.0
    try:
        for k, (a, b) in enumerate(windows):
            plan = build_excerpt_plan(doc, sample_settings, a, b, media_paths, fonts_dir)
            report = run_export(
                plan, out_dir, temp_dir, f"muestra-{k}", lambda f, k=k: progress((k + f) / len(windows)), on_process,
                scene_cache=scene_cache, scene_runner=scene_runner,
            )  # fmt: skip
            seconds = plan.duration_flicks / F
            rates.append(report["size_bytes"] / seconds)
            total_bytes += report["size_bytes"]
            total_s += seconds
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)
    length_s = (end - start) / F
    return {
        "method": "samples",
        "bytes": round(total_bytes / total_s * length_s),
        "low": round(min(rates) * length_s * (1 - SAMPLE_MARGIN)),
        "high": round(max(rates) * length_s * (1 + SAMPLE_MARGIN)),
        "duration_s": round(length_s, 3),
        "samples": len(windows),
        "sampled_s": round(total_s, 3),
    }


__all__ = ["bitrate_estimate", "sample_estimate", "sample_windows"]
