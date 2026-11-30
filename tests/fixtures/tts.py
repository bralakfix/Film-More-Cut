"""Voz sintética de Windows (SAPI) para fixtures de transcripción: el texto es CONOCIDO, así que se puede medir
la tasa de error de palabras (WER). Usa la voz «Microsoft Sabina» (es-MX) si está instalada."""

from __future__ import annotations

import re
import subprocess
import unicodedata
from pathlib import Path

VOICE_ES_MX = "Microsoft Sabina Desktop"

TEXT_ES = (
    "Hola, bienvenidos a este tutorial. Hoy vamos a aprender cómo funciona una base de datos. "
    "Primero, una tabla guarda registros organizados en filas y columnas. "
    "Después, una consulta busca los datos que necesitamos. "
    "Por último, vamos a revisar los resultados y a guardar el trabajo."
)

TEXT_ES_LONG = [
    "En esta sección explicamos el proceso completo para preparar un proyecto de edición de video.",
    "Primero importamos los archivos y revisamos que la duración y la resolución sean correctas.",
    "Después colocamos los clips en la línea de tiempo y recortamos las partes que no aportan nada.",
    "Cuando el ritmo es bueno, añadimos subtítulos para que el mensaje se entienda sin sonido.",
    "Por último, exportamos el video con la calidad adecuada y comprobamos que se vea bien en el teléfono.",
    "Recuerda guardar el proyecto con frecuencia para no perder ningún cambio importante.",
    "Si algo sale mal, siempre puedes deshacer la última acción y volver al estado anterior.",
    "Con un poco de práctica, el flujo de trabajo se vuelve rápido y muy cómodo.",
]


def available_voices() -> list[str]:
    ps = "Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | % { $_.VoiceInfo.Name }"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, check=False)
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


def speak(text: str, path: Path, voice: str = VOICE_ES_MX, rate: int = 0) -> Path:
    """Genera un WAV con la voz indicada (rate de -10 a 10)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    txt = path.with_suffix(".txt")
    txt.write_text(text, encoding="utf-8")
    ps = (
        "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SelectVoice('{voice}'); $s.Rate = {rate}; $s.SetOutputToWaveFile('{path}'); "
        f"$s.Speak([IO.File]::ReadAllText('{txt}', [Text.Encoding]::UTF8)); $s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True)
    txt.unlink(missing_ok=True)
    return path


def _read_wav(path: Path):
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as w:
        rate, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        data = np.frombuffer(w.readframes(n), dtype="<i2").astype(np.float64) / 32768
    return (data.reshape(-1, ch).mean(axis=1) if ch > 1 else data), rate


def _write_wav(path: Path, samples, rate: int) -> Path:
    import wave

    import numpy as np

    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return path


def make_silence(path: Path, seconds: float = 8.0, rate: int = 16000) -> Path:
    import numpy as np

    return _write_wav(path, np.zeros(int(seconds * rate)), rate)


def make_noise(path: Path, seconds: float = 8.0, rate: int = 16000, level: float = 0.1) -> Path:
    import numpy as np

    rng = np.random.default_rng(7)
    return _write_wav(path, rng.normal(0, level, int(seconds * rate)), rate)


def add_noise(src: Path, dst: Path, snr_db: float) -> Path:
    """Mezcla ruido blanco con la voz a una relación señal/ruido dada (dB)."""
    import numpy as np

    speech, rate = _read_wav(src)
    rms = float(np.sqrt(np.mean(speech**2)))
    noise = np.random.default_rng(11).normal(0, rms / (10 ** (snr_db / 20)), len(speech))
    return _write_wav(dst, speech + noise, rate)


def speech_spans(path: Path, min_gap_s: float = 0.25, threshold: float = 0.02) -> list[tuple[float, float]]:
    """Tramos con voz (en s) según la energía; separados por silencios de al menos `min_gap_s`. Sirve de referencia
    independiente del modelo para comprobar los tiempos de la transcripción."""
    import numpy as np

    x, rate = _read_wav(path)
    win = int(rate * 0.01)
    env = np.sqrt(np.convolve(x**2, np.ones(win) / win, mode="same"))
    voiced = env > threshold
    spans, start, last = [], None, None
    for i in np.flatnonzero(voiced):
        if start is None:
            start = last = i
        elif (i - last) / rate > min_gap_s:
            spans.append((start / rate, last / rate))
            start = i
        last = i
    if start is not None:
        spans.append((start / rate, last / rate))
    return spans


MESSY_TEXT = [
    # (tipo, valor): «s» silencio en segundos; «k» frase que se conserva; «x» fragmento que debe quitarse
    ("s", 1.6),
    ("k", "Hola, bienvenidos a este tutorial."),
    ("s", 0.35),
    ("x", "Este,"),
    ("s", 0.3),
    ("k", "Vamos a revisar una base de datos."),
    ("s", 2.2),
    ("x", "La tabla"),
    ("s", 0.12),
    ("k", "La tabla guarda registros organizados en filas."),
    ("s", 0.5),
    ("x", "Hoy vamos a ver"),
    ("s", 0.55),
    ("k", "Hoy vamos a explicar cómo funciona una consulta."),
    ("s", 1.0),
    ("x", "O sea,"),
    ("s", 0.3),
    ("k", "una consulta busca los datos que necesitamos."),
    ("s", 3.2),
]


def make_messy(path: Path, voice: str = VOICE_ES_MX, rate: int = 16000) -> tuple[Path, list[dict]]:
    """Habla con muletillas, repeticiones, un falso arranque y pausas de duración CONOCIDA.

    Cada fragmento se sintetiza por separado y se coloca en un instante exacto, de modo que se sabe qué tramos
    deben quitarse (`kind == "x"`), cuáles se conservan (`"k"`) y cuánto silencio hay entre ellos.
    Devuelve (wav, [{kind, text, start, end}]) con tiempos en segundos."""
    import numpy as np

    parts, spans, t = [], [], 0.0
    tmp = path.parent / "_messy_parts"
    tmp.mkdir(parents=True, exist_ok=True)
    for n, (kind, value) in enumerate(MESSY_TEXT):
        if kind == "s":
            parts.append(np.zeros(int(value * rate)))
            spans.append({"kind": "s", "text": "", "start": t, "end": t + value})
            t += value
            continue
        wav = tts_part = speak(value, tmp / f"part{n:02d}.wav", voice)
        samples, sr = _read_wav(wav)
        if sr != rate:
            idx = np.linspace(0, len(samples) - 1, int(len(samples) * rate / sr))
            samples = np.interp(idx, np.arange(len(samples)), samples)
        # recorta el silencio de los extremos que deja SAPI para que los tiempos sean fieles
        loud = np.flatnonzero(np.abs(samples) > 0.01)
        samples = samples[loud[0] : loud[-1] + 1] if loud.size else samples
        parts.append(samples)
        spans.append({"kind": kind, "text": value, "start": t, "end": t + len(samples) / rate})
        t += len(samples) / rate
        del tts_part
    _write_wav(path, np.concatenate(parts), rate)
    return path, spans


def normalize(text: str) -> list[str]:
    """Minúsculas, sin acentos ni puntuación: para comparar transcripciones."""
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z0-9ñ]+", text)


def wer(reference: str, hypothesis: str) -> float:
    """Tasa de error de palabras (distancia de edición sobre palabras / palabras de la referencia)."""
    r, h = normalize(reference), normalize(hypothesis)
    d = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, hw in enumerate(h, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rw != hw))
    return d[len(h)] / max(1, len(r))
