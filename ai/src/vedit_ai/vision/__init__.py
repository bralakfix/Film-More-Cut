"""Visión por computador local: seguimiento de movimiento con OpenCV (Fase 9) y detección de caras con YuNet (Fase 9b)."""

from . import faces
from .tracking import ALGORITHMS, Sample, TrackResult, analysis_size, read_frames, track

__all__ = ["ALGORITHMS", "Sample", "TrackResult", "analysis_size", "faces", "read_frames", "track"]
