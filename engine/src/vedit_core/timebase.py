"""Base temporal entera en flicks (ADR-05).

Un flick es 1/705 600 000 s. Ese valor es divisible entre las frecuencias de fotogramas
habituales (24, 25, 30, 48, 50, 60, 90, 100, 120 y sus variantes /1.001) y entre las
frecuencias de muestreo de audio comunes (44 100, 48 000, 96 000 Hz), así que los
fotogramas y las muestras se representan sin error de redondeo.
"""

from __future__ import annotations

from fractions import Fraction

FLICKS_PER_SECOND = 705_600_000


def parse_rate(value: str | float | Fraction) -> Fraction:
    """Convierte '30000/1001', '29.97', 30 o Fraction en una fracción exacta y positiva."""
    if isinstance(value, Fraction):
        rate = value
    elif isinstance(value, int):
        rate = Fraction(value)
    elif isinstance(value, float):
        rate = _from_decimal(Fraction(value))
    else:
        text = value.strip()
        if "/" in text:
            num, den = text.split("/", 1)
            rate = Fraction(int(num), int(den))
        else:
            rate = _from_decimal(Fraction(text))
    if rate <= 0:
        raise ValueError(f"Frecuencia no válida: {value!r}")
    return rate


def _from_decimal(rate: Fraction) -> Fraction:
    """Interpreta 23.976 / 29.97 / 59.94 como sus valores NTSC exactos (N*1000/1001)."""
    if rate.denominator == 1:
        return rate
    ntsc = Fraction(round(rate * Fraction(1001, 1000)) * 1000, 1001)
    if ntsc > 0 and abs(ntsc - rate) < Fraction(1, 1000):
        return ntsc
    return rate.limit_denominator(1001)


def is_exact_rate(rate: Fraction | int) -> bool:
    """True si un fotograma (o muestra) a esta frecuencia dura un número entero de flicks."""
    return (Fraction(FLICKS_PER_SECOND) / Fraction(rate)).denominator == 1


def frame_duration(rate: Fraction | int) -> Fraction:
    """Duración de un fotograma en flicks (fracción exacta)."""
    return Fraction(FLICKS_PER_SECOND) / Fraction(rate)


def frames_to_flicks(frames: int, rate: Fraction | int) -> int:
    """Inicio del fotograma `frames` en flicks. Exacto para frecuencias habituales; si no, redondea."""
    return round(frames * frame_duration(rate))


def flicks_to_frames(flicks: int, rate: Fraction | int) -> int:
    """Índice del fotograma que contiene el instante `flicks` (redondeo hacia abajo)."""
    return int((Fraction(flicks) / frame_duration(rate)).__floor__())


def samples_to_flicks(samples: int, sample_rate: int) -> int:
    return round(Fraction(samples * FLICKS_PER_SECOND, sample_rate))


def flicks_to_samples(flicks: int, sample_rate: int) -> int:
    return int(Fraction(flicks * sample_rate, FLICKS_PER_SECOND).__floor__())


def seconds_to_flicks(seconds: float | Fraction) -> int:
    return round(Fraction(seconds) * FLICKS_PER_SECOND)


def flicks_to_seconds(flicks: int) -> float:
    return flicks / FLICKS_PER_SECOND


def snap_to_frame(flicks: int, rate: Fraction | int) -> int:
    """Ajusta un instante al inicio del fotograma más cercano."""
    frames = round(Fraction(flicks) / frame_duration(rate))
    return frames_to_flicks(frames, rate)


def format_timecode(flicks: int, rate: Fraction | int) -> str:
    """Código de tiempo HH:MM:SS:FF sin drop-frame, con base nominal entera (29.97 -> 30)."""
    if flicks < 0:
        raise ValueError("El código de tiempo no admite valores negativos")
    nominal = round(Fraction(rate))
    frame = flicks_to_frames(flicks, rate)
    ff = frame % nominal
    total_s = frame // nominal
    return f"{total_s // 3600:02d}:{total_s // 60 % 60:02d}:{total_s % 60:02d}:{ff:02d}"
