"""Detección de caras con YuNet (Fase 9b): quién sale en un clip y dónde, para reencuadrar sobre la cara.

YuNet (OpenCV Zoo, MIT) se ejecuta en CPU con `cv2.FaceDetectorYN`. El clip se muestrea a pocos fotogramas por segundo (la
cámara virtual no necesita más) y las detecciones de cada muestra se enlazan en «personas» por cercanía; así se puede elegir
a quién seguir. Si no hay cara en una muestra se guarda `None`: nunca se inventa una posición.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from vedit_core.errors import VeditError

SAMPLE_FPS = 5  # muestras por segundo de la línea de tiempo
ANALYSIS_WIDTH = 640  # ancho de los fotogramas analizados (YuNet pierde caras pequeñas a menos resolución)
SCORE = 0.7  # confianza mínima de una cara
NMS = 0.3
TOP_K = 20
MAX_GAP_S = 30.0  # una persona que no se ve durante más tiempo que esto deja de enlazarse (de pie ante la cámara, mira a otro lado y vuelve)
MIN_SAMPLES = 3  # una «persona» vista en menos muestras que esto se descarta (falso positivo)
LINK_FACTOR = 1.5  # distancia máxima entre muestras, en veces el tamaño de la cara (con un mínimo)
LINK_MIN = 0.12


@dataclass
class Face:
    cx: float
    cy: float
    w: float
    h: float
    score: float


@dataclass
class Person:
    """Una cara seguida a lo largo del clip: una entrada por muestra, `None` donde no se vio."""

    samples: list[Face | None]

    @property
    def seen(self) -> int:
        return sum(f is not None for f in self.samples)

    @property
    def weight(self) -> float:
        return sum(f.w * f.h * f.score for f in self.samples if f)


@dataclass
class FaceResult:
    people: list[Person]
    total: int
    size: tuple[int, int]
    notes: list[str] = field(default_factory=list)


def _cv2():
    try:
        import cv2
    except ImportError as exc:  # pragma: no cover - dependencia declarada
        raise VeditError("faces.no_opencv", "Falta OpenCV para detectar caras.") from exc
    return cv2


def analysis_size(src_w: int, src_h: int) -> tuple[int, int]:
    w = min(ANALYSIS_WIDTH, src_w)
    h = max(2, round(src_h * w / src_w / 2) * 2)
    return w - w % 2, h


def make_detector(model: Path, size: tuple[int, int]):
    """El modelo se lee como bytes: OpenCV no abre rutas con tildes en Windows."""
    cv2 = _cv2()
    data = np.frombuffer(model.read_bytes(), dtype=np.uint8)
    return cv2.FaceDetectorYN.create("onnx", data, np.empty(0, np.uint8), size, SCORE, NMS, TOP_K)


def detect_frame(detector, frame: np.ndarray) -> list[Face]:
    h, w = frame.shape[:2]
    detector.setInputSize((w, h))
    _, found = detector.detect(frame)
    faces = []
    for row in found if found is not None else []:
        x, y, bw, bh = (float(v) for v in row[:4])
        # La caja puede salirse un poco de la imagen: se recorta a ella.
        x0, y0, x1, y1 = max(0.0, x), max(0.0, y), min(float(w), x + bw), min(float(h), y + bh)
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue
        faces.append(Face(((x0 + x1) / 2) / w, ((y0 + y1) / 2) / h, (x1 - x0) / w, (y1 - y0) / h, float(row[14])))
    return faces


def link(per_sample: list[list[Face]], fps: float = SAMPLE_FPS) -> list[Person]:
    """Enlaza las caras de muestras consecutivas en personas (greedy por cercanía) y las ordena por protagonismo."""
    max_gap = max(1, round(MAX_GAP_S * fps))
    people: list[Person] = []
    last_seen: list[int] = []
    last_face: list[Face] = []
    n = len(per_sample)
    for i, faces in enumerate(per_sample):
        free = [k for k in range(len(people)) if i - last_seen[k] <= max_gap]
        pairs = []
        for fi, f in enumerate(faces):
            for k in free:
                prev = last_face[k]
                d = math.hypot(f.cx - prev.cx, f.cy - prev.cy)
                if d <= max(LINK_MIN, LINK_FACTOR * max(prev.w, f.w)):
                    pairs.append((d, fi, k))
        used_f: set[int] = set()
        used_p: set[int] = set()
        for _d, fi, k in sorted(pairs):
            if fi in used_f or k in used_p:
                continue
            used_f.add(fi)
            used_p.add(k)
            people[k].samples[i] = faces[fi]
            last_seen[k] = i
            last_face[k] = faces[fi]
        for fi, f in enumerate(faces):
            if fi not in used_f:
                p = Person([None] * n)
                p.samples[i] = f
                people.append(p)
                last_seen.append(i)
                last_face.append(f)
    people = [p for p in people if p.seen >= MIN_SAMPLES]
    people.sort(key=lambda p: p.weight, reverse=True)
    return people


def find_faces(
    frames: Iterator[np.ndarray],
    model: Path,
    total: int,
    progress: Callable[[float], None] = lambda _f: None,
    check: Callable[[], None] = lambda: None,
) -> FaceResult:
    """Detecta las caras de todos los fotogramas y las agrupa en personas (la más protagonista primero)."""
    detector = None
    per_sample: list[list[Face]] = []
    size = (0, 0)
    for i, frame in enumerate(frames):
        check()
        h, w = frame.shape[:2]
        size = (w, h)
        if detector is None:
            detector = make_detector(model, size)
        per_sample.append(detect_frame(detector, frame))
        if total:
            progress(min(0.98, (i + 1) / total))
    if not per_sample:
        raise VeditError("faces.no_frames", "No se pudieron leer fotogramas del clip.")
    people = link(per_sample)
    notes = []
    if not people:
        notes.append("No se detectó ninguna cara en el clip.")
    return FaceResult(people, len(per_sample), size, notes)
