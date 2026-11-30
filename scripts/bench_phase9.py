"""Mide el seguimiento de movimiento y la generación de versiones (alimenta docs/RENDIMIENTO.md).

Uso:  .\\.venv\\Scripts\\python.exe scripts\\bench_phase9.py
- Seguimiento: 20 s (600 fotogramas) de `long_720p.mp4` analizados a 320 px de ancho con CSRT y con KCF.
- Máscaras: tiempo de calcular la imagen de la máscara (PGM) a 1080p para cada forma.
"""

from __future__ import annotations

import sys
import time
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

import make_fixtures  # noqa: E402

from vedit_ai import vision  # noqa: E402
from vedit_engine.effects import mask as M  # noqa: E402


def main() -> None:
    media = make_fixtures.build()
    path = media["long_720p.mp4"]
    size = vision.analysis_size(1280, 720)
    print(f"Seguimiento · {size[0]}×{size[1]} · 600 fotogramas")
    for algorithm in ("csrt", "kcf"):
        t0 = time.perf_counter()
        frames = vision.read_frames(path, 0.0, 20.0, Fraction(1), Fraction(30), size)
        result = vision.track(frames, (0.4, 0.4, 0.2, 0.25), 600, algorithm)
        dt = time.perf_counter() - t0
        print(
            f"  {algorithm.upper():<5}{dt:>6.1f} s · {len(result.samples) / dt:>6.0f} fotogramas/s · {len(result.samples)} muestras"
        )
    print("\nMáscaras · imagen PGM a 1920×1080")
    cases = {
        "elipse (original)": {"shape": "ellipse", "feather": 0.1},
        "rectángulo redondeado": {"shape": "rounded", "feather": 0.1},
        "polígono (8 lados)": {"shape": "polygon", "sides": 8, "feather": 0.1},
        "estrella (5 puntas)": {"shape": "star", "sides": 5, "feather": 0.1},
        "libre (32 puntos)": {"shape": "free", "points": [[0.5 + 0.4 * (i % 2 + 1) / 2 * __import__("math").cos(i / 32 * 6.283), 0.5 + 0.4 * (i % 2 + 1) / 2 * __import__("math").sin(i / 32 * 6.283)] for i in range(32)], "feather": 0.1},
        "estrella − círculo + rectángulo": {
            "shape": "star", "feather": 0.1,
            "also": [{"shape": "ellipse", "w": 0.2, "h": 0.2, "op": "subtract"}, {"shape": "rect", "w": 0.3, "h": 0.1, "op": "add"}],
        },
    }  # fmt: skip
    for name, mask in cases.items():
        t0 = time.perf_counter()
        M.pgm(mask, 1920, 1080)
        print(f"  {name:<34}{(time.perf_counter() - t0) * 1000:>7.0f} ms")


if __name__ == "__main__":
    main()
