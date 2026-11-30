"""Seguimiento de movimiento (Fase 9): sigue un objeto por los fotogramas de un clip con OpenCV (CSRT, sin modelos).

El usuario marca un cuadro sobre el objeto en un fotograma; el seguidor lo busca en los siguientes y devuelve una muestra por
fotograma del PROYECTO (centro y tamaño como fracción de la imagen del medio, ya con la velocidad del clip aplicada). Si
pierde el objeto durante demasiados fotogramas, se detiene y lo dice: nunca inventa una trayectoria.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

import numpy as np

from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
ALGORITHMS = {"csrt": "TrackerCSRT_create", "kcf": "TrackerKCF_create"}
ANALYSIS_WIDTH = 320  # ancho de los fotogramas que se analizan (el seguimiento no necesita más)
LOST_LIMIT = 10  # fotogramas seguidos sin ver el objeto antes de darlo por perdido
MIN_BOX = 0.02  # lado mínimo del cuadro (fracción de la imagen)


@dataclass
class Sample:
    cx: float
    cy: float
    w: float
    h: float
    ok: bool


@dataclass
class TrackResult:
    samples: list[Sample]
    size: tuple[int, int]
    lost_at: int | None = None
    algorithm: str = "csrt"
    notes: list[str] = field(default_factory=list)


def _cv2():
    try:
        import cv2
    except ImportError as exc:  # pragma: no cover - dependencia declarada
        raise VeditError("tracking.no_opencv", "Falta OpenCV para el seguimiento de movimiento.") from exc
    return cv2


def analysis_size(src_w: int, src_h: int) -> tuple[int, int]:
    w = ANALYSIS_WIDTH
    h = max(2, round(src_h * w / src_w / 2) * 2)
    return w, h


def read_frames(
    path: Path,
    start_s: float,
    span_s: float,
    speed: Fraction,
    fps: Fraction,
    size: tuple[int, int],
    on_process: Callable[[subprocess.Popen], None] = lambda _p: None,
    fps_round: str = "near",
) -> Iterator[np.ndarray]:
    """Fotogramas BGR del tramo [start_s, start_s + span_s) del medio, a la velocidad `speed` y al ritmo del proyecto.

    `fps_round` es el redondeo del filtro `fps`: cuando varios fotogramas del medio caen en el mismo instante de salida se
    queda con el ÚLTIMO. Con «near» y un ritmo mucho menor que el del medio eso adelanta la muestra hasta medio periodo
    (30→5 fps: 2 fotogramas, 0,07 s); con «up» la muestra es el fotograma que cae justo en el instante."""
    w, h = size
    vf = f"setpts=PTS*{speed.denominator}/{speed.numerator},fps={fps.numerator}/{fps.denominator}:round={fps_round},scale={w}:{h}"
    cmd = [
        str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-ss", f"{start_s:.6f}", "-t", f"{span_s:.6f}", "-i", str(path),
        "-an", "-sn", "-vf", vf, "-pix_fmt", "bgr24", "-f", "rawvideo", "-",
    ]  # fmt: skip
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    on_process(proc)
    assert proc.stdout is not None
    n = w * h * 3
    try:
        while True:
            raw = proc.stdout.read(n)
            if len(raw) < n:
                break
            yield np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def track(
    frames: Iterator[np.ndarray],
    box: tuple[float, float, float, float],
    total: int,
    algorithm: str = "csrt",
    progress: Callable[[float], None] = lambda _f: None,
) -> TrackResult:
    """Sigue `box` (x, y, ancho, alto como fracción de la imagen, esquina superior izquierda) desde el primer fotograma.
    `total` es cuántos fotogramas se esperan (solo para informar del avance)."""
    cv2 = _cv2()
    if algorithm not in ALGORITHMS:
        raise VeditError("tracking.bad_algorithm", "El seguidor debe ser «csrt» (preciso) o «kcf» (rápido).")
    x, y, bw, bh = box
    if not (0 <= x < 1 and 0 <= y < 1 and bw >= MIN_BOX and bh >= MIN_BOX and x + bw <= 1.0001 and y + bh <= 1.0001):
        raise VeditError("tracking.bad_box", "El cuadro del objeto debe estar dentro de la imagen y no ser diminuto.")
    samples: list[Sample] = []
    tracker = None
    last = (x, y, bw, bh)
    misses = 0
    size = (0, 0)
    lost_at: int | None = None
    for i, frame in enumerate(frames):
        h, w = frame.shape[:2]
        size = (w, h)
        if tracker is None:
            tracker = getattr(cv2.legacy, ALGORITHMS[algorithm])()
            tracker.init(frame, (round(x * w), round(y * h), max(4, round(bw * w)), max(4, round(bh * h))))
            samples.append(Sample(x + bw / 2, y + bh / 2, bw, bh, True))
            continue
        ok, (px, py, pw, ph) = tracker.update(frame)
        if ok and pw > 1 and ph > 1:
            last = (px / w, py / h, pw / w, ph / h)
            misses = 0
        else:
            misses += 1
            if misses > LOST_LIMIT:
                last_ok = i - misses  # último fotograma en que se vio el objeto
                samples = samples[: last_ok + 1]
                lost_at = last_ok + 1
                break
        lx, ly, lw, lh = last
        samples.append(Sample(min(1.0, max(0.0, lx + lw / 2)), min(1.0, max(0.0, ly + lh / 2)), lw, lh, ok))
        if total:
            progress(min(0.99, (i + 1) / total))
    if not samples:
        raise VeditError("tracking.no_frames", "No se pudieron leer fotogramas del clip desde ese punto.")
    notes = []
    if lost_at is not None:
        notes.append(f"Se perdió el objeto en el fotograma {lost_at}: el seguimiento llega hasta ahí.")
    return TrackResult(samples, size, lost_at, algorithm, notes)
