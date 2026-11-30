"""Detección de silencio en el audio (FFmpeg `silencedetect`), independiente de la transcripción."""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_START = re.compile(r"silence_start:\s*(-?[\d.]+)")
_END = re.compile(r"silence_end:\s*(-?[\d.]+)")


def parse_silencedetect(stderr: str, duration_s: float | None = None) -> list[tuple[int, int]]:
    """Intervalos de silencio (flicks) a partir de la salida de `silencedetect`."""
    spans: list[tuple[int, int]] = []
    start: float | None = None
    for line in stderr.splitlines():
        if (m := _START.search(line)) is not None:
            start = max(0.0, float(m.group(1)))
        elif (m := _END.search(line)) is not None and start is not None:
            spans.append((tb.seconds_to_flicks(start), tb.seconds_to_flicks(float(m.group(1)))))
            start = None
    if start is not None and duration_s is not None and duration_s > start:
        spans.append((tb.seconds_to_flicks(start), tb.seconds_to_flicks(duration_s)))  # silencio hasta el final
    return [(s, e) for s, e in spans if e > s]


def detect_silences(
    ffmpeg: Path,
    media_path: Path,
    *,
    noise_db: float = -35.0,
    min_s: float = 0.25,
    duration_s: float | None = None,
    on_process: Callable[[subprocess.Popen], None] = lambda _p: None,
) -> list[tuple[int, int]]:
    """Silencios del audio del medio, en tiempo de origen. Lanza un error legible si FFmpeg falla."""
    cmd = [
        str(ffmpeg),
        "-hide_banner",
        "-nostats",
        "-i",
        str(media_path),
        "-vn",
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_s}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_NO_WINDOW,
    )
    on_process(proc)
    _, err = proc.communicate()
    if proc.returncode != 0:
        raise VeditError("analysis.silence_failed", "No se pudo analizar el silencio del audio.", err[-300:])
    return parse_silencedetect(err, duration_s)
