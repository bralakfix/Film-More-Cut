"""Monitores de color (Fase 12): histograma RGB, forma de onda de luminancia y vectorscopio de un fotograma.

Se calculan sobre el fotograma tal como se exporta (mismo plan que «Fotograma»), no sobre la vista previa: miden lo que
va a salir en el archivo. Luminancia y croma con los coeficientes Rec. 709 sobre RGB 0–255 (rango completo). Los datos
son conteos normalizados (0–1, el máximo de cada monitor vale 1) para que la interfaz los dibuje sin más cálculos.
"""

from __future__ import annotations

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722])
WAVE_COLUMNS, WAVE_LEVELS = 160, 100  # forma de onda: columnas de la imagen × niveles de luminancia (0–100 %)
VECTOR_SIZE = 96  # vectorscopio: rejilla Cb × Cr
CLIP_LOW, CLIP_HIGH = 2, 253  # por debajo / encima de esto (0–255) se cuenta como recortado


def _norm(a: np.ndarray) -> list:
    peak = float(a.max())
    return np.round(a / peak, 4).tolist() if peak > 0 else a.astype(float).tolist()


def scopes(rgb: np.ndarray) -> dict:
    """`rgb`: imagen (alto, ancho, 3) uint8. Devuelve los tres monitores y cuánto hay recortado en negro y en blanco."""
    img = np.asarray(rgb, dtype=np.float64)
    h, w, _ = img.shape
    y = img @ LUMA  # 0–255
    hist = {name: np.bincount(img[..., i].astype(np.int64).ravel(), minlength=256)[:256] for i, name in enumerate("rgb")}
    hist["y"] = np.bincount(np.clip(np.rint(y), 0, 255).astype(np.int64).ravel(), minlength=256)[:256]
    peak = max(int(v.max()) for v in hist.values())
    histogram = {k: np.round(v / peak, 4).tolist() for k, v in hist.items()}

    ncols = min(WAVE_COLUMNS, w)  # nunca más columnas que píxeles (quedarían columnas vacías)
    cols = np.minimum((np.arange(w) * ncols) // w, ncols - 1)
    levels = np.clip(np.rint(y / 255 * (WAVE_LEVELS - 1)), 0, WAVE_LEVELS - 1).astype(np.int64)
    wave = np.zeros((WAVE_LEVELS, ncols))
    np.add.at(wave, (levels, np.broadcast_to(cols, (h, w))), 1)

    # Croma Rec. 709 normalizada (−0,5…0,5): Cb hacia la derecha (azul), Cr hacia arriba (rojo), como un vectorscopio.
    cb = (img[..., 2] - y) / (2 * (1 - LUMA[2])) / 255
    cr = (img[..., 0] - y) / (2 * (1 - LUMA[0])) / 255
    half = VECTOR_SIZE // 2
    vx = np.clip(np.rint(cb * 2 * half + half), 0, VECTOR_SIZE - 1).astype(np.int64)
    vy = np.clip(np.rint(-cr * 2 * half + half), 0, VECTOR_SIZE - 1).astype(np.int64)
    vector = np.zeros((VECTOR_SIZE, VECTOR_SIZE))
    np.add.at(vector, (vy, vx), 1)

    total = h * w
    return {
        "histogram": histogram,
        "waveform": {"columns": ncols, "levels": WAVE_LEVELS, "data": _norm(np.log1p(wave))},
        "vectorscope": {"size": VECTOR_SIZE, "data": _norm(np.log1p(vector))},
        "clipped_black": round(float((y < CLIP_LOW).sum()) / total * 100, 2),
        "clipped_white": round(float((y > CLIP_HIGH).sum()) / total * 100, 2),
        "size": [w, h],
    }


def vector_target(rgb: tuple[float, float, float]) -> tuple[float, float]:
    """Posición (x, y) entre 0 y 1 de un color puro en el vectorscopio (para dibujar las marcas R, G, B, C, M, Y)."""
    r, g, b = (v * 255 for v in rgb)
    y = r * LUMA[0] + g * LUMA[1] + b * LUMA[2]
    cb = (b - y) / (2 * (1 - LUMA[2])) / 255
    cr = (r - y) / (2 * (1 - LUMA[0])) / 255
    return 0.5 + cb, 0.5 - cr


__all__ = ["scopes", "vector_target"]
