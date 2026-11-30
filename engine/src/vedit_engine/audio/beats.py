"""Detección de ritmo (Fase 12, sin modelos): tempo y posición de cada tiempo de una música.

1. Fuerza de ataque: flujo espectral (lo que crece la magnitud logarítmica de un fotograma al siguiente), sin la media
   local, a ~86 fotogramas por segundo.
2. Tempo: autocorrelación de esa curva entre 60 y 200 BPM, con preferencia suave por los tempos cercanos a 120 (para
   no elegir la mitad o el doble del tempo real).
3. Tiempos: programación dinámica (D. Ellis, «Beat Tracking by Dynamic Programming», 2007): la secuencia de tiempos que
   mejor coincide con los ataques sin alejarse del periodo del tempo.
"""

from __future__ import annotations

import numpy as np

SR = 22050
N_FFT = 1024
HOP = 256  # 11,6 ms
FPS = SR / HOP
BPM_RANGE = (60.0, 200.0)
BPM_PREFERRED, BPM_SPREAD = 120.0, 1.0  # centro y anchura (octavas) de la preferencia de tempo
TIGHTNESS = 100.0  # cuánto castiga la programación dinámica alejarse del periodo
MAX_FREQ = 8000.0
# El flujo espectral sube en cuanto el golpe entra en la ventana de análisis, antes de su centro: los tiempos salían
# 32 ms antes (medido con baterías sintéticas de 90 a 174 BPM, constante a ±1 ms). Se corrige con esta constante.
ONSET_LAG_S = 0.032
# ¿Hay golpes? Pico (percentil 99) del flujo frente a su mediana. Medido: ruido 1,2; tono fijo 2,2; baterías y canción
# sintéticas 5,6–6,8 (también 30 dB más bajas). Por debajo de este umbral no se marca ningún tiempo.
MIN_PEAKINESS = 2.5


def onset_envelope(x: np.ndarray, sr: int = SR) -> np.ndarray:
    """Fuerza de ataque por fotograma (≥ 0, normalizada a desviación 1) de un audio mono."""
    if len(x) < N_FFT:
        return np.zeros(0)
    frames = 1 + (len(x) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(frames)[:, None]
    spec = np.abs(np.fft.rfft(x[idx] * np.hanning(N_FFT), axis=1))
    spec = spec[:, : int(MAX_FREQ / sr * N_FFT)]
    logmag = np.log1p(1000 * spec)
    flux = np.maximum(0.0, np.diff(logmag, axis=0)).sum(axis=1)
    flux = np.concatenate([[0.0], flux])
    if np.percentile(flux, 99) < MIN_PEAKINESS * max(float(np.median(flux)), 1e-9):
        return np.zeros(len(flux))  # sin golpes: ruido, un tono, silencio
    win = int(FPS)  # sin la tendencia lenta (cambios de volumen de la canción)
    local = np.convolve(flux, np.ones(win) / win, "same")
    env = np.maximum(0.0, flux - local)
    sd = env.std()
    return env / sd if sd > 0 else env


def estimate_tempo(env: np.ndarray) -> float:
    """Tempo (BPM) por autocorrelación de la fuerza de ataque."""
    n = len(env)
    if n < 4 * FPS:
        return 0.0
    spec = np.fft.rfft(env - env.mean(), 2 * n)
    ac = np.fft.irfft(np.abs(spec) ** 2)[:n]
    lo, hi = int(FPS * 60 / BPM_RANGE[1]), int(FPS * 60 / BPM_RANGE[0]) + 1
    lags = np.arange(lo, min(hi, n))
    bpm = 60 * FPS / lags
    weight = np.exp(-0.5 * (np.log2(bpm / BPM_PREFERRED) / BPM_SPREAD) ** 2)
    score = ac[lags] * weight
    i = int(np.argmax(score))
    # Afinado: vértice de la parábola por los tres valores de autocorrelación alrededor del máximo.
    if 0 < i < len(lags) - 1:
        a, b, c = ac[lags[i - 1]], ac[lags[i]], ac[lags[i + 1]]
        den = a - 2 * b + c
        lag = lags[i] + (0.5 * (a - c) / den if den else 0.0)
    else:
        lag = float(lags[i])
    return float(60 * FPS / lag)


def track_beats(env: np.ndarray, bpm: float) -> np.ndarray:
    """Fotogramas de los tiempos (programación dinámica de Ellis)."""
    if bpm <= 0 or not len(env) or env.max() <= 0:
        return np.zeros(0, dtype=int)
    period = 60 * FPS / bpm
    g = np.exp(-0.5 * (np.arange(-int(period), int(period) + 1) / (period / 32)) ** 2)
    local = np.convolve(env, g, "same")
    window = np.arange(-int(round(2 * period)), -int(round(period / 2)) + 1)
    penalty = -TIGHTNESS * np.log(-window / period) ** 2
    score = local.copy()
    back = np.full(len(env), -1)
    for i in range(len(env)):
        z = i + window
        ok = z >= 0
        if not ok.any():
            continue
        cand = penalty[ok] + score[z[ok]]
        j = int(np.argmax(cand))
        if cand[j] > 0:
            score[i] = local[i] + cand[j]
            back[i] = z[ok][j]
    # Último tiempo: el mejor de la parte final (último periodo) con puntuación alta; después, hacia atrás.
    tail = np.arange(max(0, len(env) - int(period)), len(env))
    i = int(tail[np.argmax(score[tail])])
    beats = []
    while i >= 0:
        beats.append(i)
        i = int(back[i])
    beats = np.array(beats[::-1])
    # Fuera los tiempos de los silencios del principio y del final (sin ataques alrededor).
    strong = local[beats] > 0.5 * np.sqrt(np.mean(local[beats] ** 2))
    if not strong.any():
        return np.zeros(0, dtype=int)
    first, last = int(np.argmax(strong)), len(strong) - 1 - int(np.argmax(strong[::-1]))
    return beats[first : last + 1]


def detect(x: np.ndarray, sr: int = SR) -> dict:
    """Tempo y tiempos (segundos desde el comienzo de `x`, audio mono a `sr`)."""
    env = onset_envelope(x, sr)
    bpm = estimate_tempo(env)
    beats = track_beats(env, bpm)
    return {"bpm": round(bpm, 1), "beats": [round(float(b) / FPS + ONSET_LAG_S, 4) for b in beats]}


__all__ = ["SR", "detect", "estimate_tempo", "onset_envelope", "track_beats"]
