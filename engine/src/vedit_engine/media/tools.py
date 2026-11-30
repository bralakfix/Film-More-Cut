"""Herramientas de medios de la Fase 10 que trabajan sobre el archivo original con FFmpeg (sin modelos):

- Estabilización: análisis del movimiento con `vidstabdetect` (archivo .trf); la exportación lo aplica con
  `vidstabtransform` (render/plan.py).
- Detección de escenas: `scdet` sobre una versión reducida del vídeo; devuelve los instantes de corte.
- Reproducción inversa: un vídeo nuevo con el tramo pedido al revés (imagen y sonido), hecho por trozos para que la
  memoria no dependa de la duración (`reverse` guarda en memoria todos los fotogramas que invierte).
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from . import ffmpeg

F = tb.FLICKS_PER_SECOND
Progress = Callable[[float], None]
OnProcess = Callable[[subprocess.Popen], None]

# ---- Utilidades ---------------------------------------------------------------------------------------------------------


def secs(flicks: int) -> str:
    return f"{flicks / F:.6f}"


def filter_path(path: Path) -> str:
    """Ruta como valor de un filtro de FFmpeg (barras normales, ':' y comillas escapados)."""
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


# ---- Estabilización -----------------------------------------------------------------------------------------------------

SHAKINESS = 6  # 1–10: cuánto tiembla el vídeo (más = analiza movimientos más bruscos)
ACCURACY = 15  # 1–15: precisión del análisis


def stabilize_detect(
    path: Path, start: int, span: int, trf: Path, progress: Progress = lambda _f: None,
    on_process: OnProcess = lambda _p: None,
) -> None:  # fmt: skip
    """Analiza el movimiento de [start, start + span) del medio y guarda las transformaciones en `trf`."""
    trf.parent.mkdir(parents=True, exist_ok=True)
    detect = f"vidstabdetect=shakiness={SHAKINESS}:accuracy={ACCURACY}:stepsize=6:result='{filter_path(trf)}'"
    args = ["-ss", secs(start), "-t", secs(span), "-i", str(path), "-an", "-vf", detect, "-f", "null", "-"]
    ffmpeg.run_with_progress(args, span, progress, on_process)
    if not trf.is_file() or trf.stat().st_size == 0:
        raise VeditError("stabilize.failed", "El análisis de la estabilización no produjo resultados.")


def stabilize_transform(trf: Path, smoothing: int) -> str:
    """Filtro que aplica la estabilización analizada. `optzoom=1` amplía lo justo para que no se vean bordes negros."""
    return (
        f"vidstabtransform=input='{filter_path(trf)}':smoothing={smoothing}:optzoom=1:interpol=bicubic,"
        "unsharp=5:5:0.6:3:3:0.0"
    )


# ---- Detección de escenas -----------------------------------------------------------------------------------------------

_SCD = re.compile(r"lavfi\.scd\.score:\s*([\d.]+),\s*lavfi\.scd\.time:\s*([\d.]+)")


def detect_scenes(
    path: Path, start: int, span: int, threshold: float = 10.0, min_scene: int = F // 2,
    on_process: OnProcess = lambda _p: None,
) -> list[dict]:  # fmt: skip
    """Cortes de escena en [start, start + span) del medio: [{time (flicks del medio), score}], ordenados.

    `threshold` (0–100) es el cambio mínimo entre fotogramas; los cortes a menos de `min_scene` del anterior (o de los
    bordes) se descartan para no partir en trozos de unos pocos fotogramas."""
    cmd = [
        str(ffmpeg.find_ffmpeg().ffmpeg), "-hide_banner", "-nostats", "-v", "info", "-ss", secs(start), "-t", secs(span),
        "-i", str(path), "-an", "-sn", "-vf", f"scale=320:-2,scdet=threshold={threshold:g}", "-f", "null", "-",
    ]  # fmt: skip
    proc = subprocess.Popen(
        cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
        creationflags=ffmpeg._NO_WINDOW,
    )  # fmt: skip
    on_process(proc)
    _, err = proc.communicate()
    if proc.returncode != 0:
        lines = err.strip().splitlines()
        raise VeditError("scenes.failed", "No se pudo analizar el vídeo.", lines[-1] if lines else None)
    cuts: list[dict] = []
    for match in _SCD.finditer(err):
        t = start + int(Fraction(match.group(2)) * F)
        if t - (cuts[-1]["time"] if cuts else start) < min_scene or start + span - t < min_scene:
            continue
        cuts.append({"time": t, "score": float(match.group(1))})
    return cuts


# ---- Reproducción inversa -----------------------------------------------------------------------------------------------

REVERSE_MEMORY = 512 * 2**20  # memoria máxima para los fotogramas de un trozo (`reverse` los guarda todos)


def reverse_chunk_seconds(width: int, height: int, fps: float) -> float:
    """Duración de cada trozo: los fotogramas de un trozo (YUV 4:2:0) caben en REVERSE_MEMORY."""
    frames = REVERSE_MEMORY / max(1, width * height * 1.5)
    return max(0.5, min(20.0, frames / max(1.0, fps)))


def reverse_media(
    path: Path, start: int, span: int, out: Path, work: Path, *, width: int, height: int, fps: Fraction,
    has_audio: bool, encoder: str = "libx264", progress: Progress = lambda _f: None,
    on_process: OnProcess = lambda _p: None,
) -> None:  # fmt: skip
    """Escribe en `out` (MP4 H.264 + AAC) el tramo [start, start + span) del medio al revés.

    La imagen se invierte por trozos (cada uno cabe en memoria) que se unen en orden inverso sin recodificar. El sonido se
    invierte aparte en PCM (exacto a la muestra) y se codifica una sola vez al unir: así no hay huecos entre trozos y el
    sonido sigue a la imagen."""
    work.mkdir(parents=True, exist_ok=True)
    chunk = Fraction(reverse_chunk_seconds(width, height, float(fps))).limit_denominator(1000)
    frame = Fraction(fps.denominator, fps.numerator)
    chunk = max(frame, (chunk // frame) * frame)  # trozos de fotogramas enteros
    total = Fraction(span, F)
    bounds: list[tuple[Fraction, Fraction]] = []
    t = Fraction(0)
    while t < total:
        bounds.append((t, min(chunk, total - t)))
        t += chunk
    enc = ["-c:v", encoder, "-pix_fmt", "yuv420p"]
    enc += ["-preset", "veryfast", "-crf", "16"] if encoder == "libx264" else ["-preset", "p4", "-cq", "18", "-b:v", "0"]
    base = Fraction(start, F)
    steps = len(bounds) + (2 if has_audio else 1)
    parts: list[Path] = []
    for i, (offset, length) in enumerate(bounds):
        part = work / f"rev-{i:05d}.mp4"
        # -sn: las partes no llevan subtítulos. Es una protección explícita: el MP4 de FFmpeg 8.1 no elige pistas de
        # subtítulos por su cuenta, pero así no depende de ello (p. ej. teletexto o ARIB de un .ts sin decodificador).
        args = ["-ss", f"{float(base + offset):.6f}", "-t", f"{float(length):.6f}", "-i", str(path), "-an", "-sn",
                "-vf", f"fps={fps.numerator}/{fps.denominator},reverse", *enc, "-g", "1000000", "-f", "mp4", str(part)]  # fmt: skip
        ffmpeg.run_with_progress(args, None, lambda _f: None, on_process)
        parts.append(part)
        progress((i + 1) / steps)
    listing = work / "rev-list.txt"
    listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in reversed(parts)), encoding="utf-8")
    inputs = ["-f", "concat", "-safe", "0", "-i", str(listing)]
    maps = ["-map", "0:v"]
    if has_audio:
        wav = work / "rev-audio.wav"
        ffmpeg.run_with_progress(
            ["-ss", f"{float(base):.6f}", "-t", f"{float(total):.6f}", "-i", str(path), "-vn", "-af", "areverse",
             "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(wav)],
            None, lambda _f: None, on_process,
        )  # fmt: skip
        progress((len(bounds) + 1) / steps)
        inputs += ["-i", str(wav)]
        maps += ["-map", "1:a", "-c:a", "aac", "-b:a", "192k"]
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.run_with_progress(
        [*inputs, *maps, "-c:v", "copy", "-t", f"{float(total):.6f}", "-movflags", "+faststart", "-f", "mp4", str(out)],
        None, lambda _f: None, on_process,
    )  # fmt: skip
    for p in [*parts, listing, work / "rev-audio.wav"]:
        p.unlink(missing_ok=True)
    progress(1.0)
