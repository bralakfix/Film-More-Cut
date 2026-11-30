"""Sincronizar audio externo (Fase 12, sin modelos): dónde encaja el sonido de la cámara dentro de otra grabación del
mismo momento (una grabadora o un micrófono de solapa).

Correlación cruzada con ponderación PHAT (solo la fase de cada frecuencia): no le importa que los dos micrófonos suenen
distinto (uno lejano y con eco, otro cercano), solo que oyen los mismos sucesos. El pico se afina entre muestras con una
parábola. Medido: error < 0,03 ms con voz sintética degradada (eco, sin graves, ruido) y 0,02 ms con tu grabación real;
una grabadora de 30 minutos frente a 2 minutos de cámara se resuelve en 1 s.

Fiabilidad, con dos medidas (en desviaciones típicas de la correlación):
- `score`: cuánto destaca el pico. Medido con tu grabación real frente a una copia degradada: 102–193; con ruido u otra
  voz: 5–6. Se exige 15.
- `ratio`: pico frente al segundo más alto fuera de su entorno. Real: 2,9–3,0; audio que se repite (frases o música
  en bucle): 1,46. Se exige 1,8, para no elegir una repetición equivocada.
"""

from __future__ import annotations

import numpy as np

SR = 4000  # la voz y los golpes bastan para alinear; más frecuencia solo gasta memoria
MIN_SCORE = 15.0
MIN_RATIO = 1.8
GUARD_S = 0.02  # entorno del pico que no cuenta como «segundo pico»


def find_offset(excerpt: np.ndarray, other: np.ndarray, sr: int = SR) -> dict:
    """Posición (s) de `excerpt` dentro de `other` (puede ser negativa si `other` empezó después) y la confianza.

    `excerpt` es el audio de la cámara; `other`, el de la grabadora. `offset_s` = segundo de `other` en el que suena el
    primer instante de `excerpt`."""
    a = np.asarray(excerpt, dtype=np.float64)
    b = np.asarray(other, dtype=np.float64)
    if len(a) < sr or len(b) < sr:
        return {"offset_s": 0.0, "score": 0.0, "ratio": 0.0, "reliable": False}
    a = a - a.mean()
    b = b - b.mean()
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    cross = np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n))
    mag = np.abs(cross)
    if mag.max() == 0:  # silencio en alguna de las dos
        return {"offset_s": 0.0, "score": 0.0, "ratio": 0.0, "reliable": False}
    cross /= mag + 1e-12 * mag.max()  # PHAT
    corr = np.fft.irfft(cross, n)
    # Retardos de −(len(a) − 1) a len(b) − 1: los negativos están al final del vector circular.
    lags = np.concatenate([np.arange(0, len(b)), np.arange(-(len(a) - 1), 0)])
    values = np.concatenate([corr[: len(b)], corr[n - (len(a) - 1) :]])
    i = int(np.argmax(values))
    peak = values[i]
    mean, sd = float(values.mean()), float(values.std()) or 1.0
    guard = int(GUARD_S * sr)
    mask = np.abs(lags - lags[i]) > guard
    second = float(values[mask].max()) if mask.any() else mean
    # Afinado entre muestras: vértice de la parábola por el pico y sus vecinos.
    frac = 0.0
    if 0 < i < len(values) - 1 and lags[i - 1] == lags[i] - 1 and lags[i + 1] == lags[i] + 1:
        y0, y1, y2 = values[i - 1], peak, values[i + 1]
        den = y0 - 2 * y1 + y2
        frac = 0.5 * (y0 - y2) / den if den else 0.0
    score = (peak - mean) / sd
    ratio = score / max((second - mean) / sd, 1.0)
    return {
        "offset_s": float((lags[i] + frac) / sr),
        "score": round(float(score), 1),
        "ratio": round(float(ratio), 2),
        "reliable": bool(score >= MIN_SCORE and ratio >= MIN_RATIO),
    }


__all__ = ["MIN_RATIO", "MIN_SCORE", "SR", "find_offset"]
