"""Rampas de velocidad (Fase 9): la velocidad de un clip cambia a lo largo de su material.

Una rampa se materializa como una SUCESIÓN de clips contiguos de velocidad constante (cada uno con su `speed` racional):
así todo lo que ya entiende la velocidad constante —el mapeo de tiempos, los subtítulos, el audio con tono conservado, las
transiciones, la exportación por segmentos— funciona sin cambios. Cuantos más escalones, más suave el cambio (por defecto
16; nunca menos de 2 fotogramas por escalón).

Los puntos de la rampa se dan sobre el MATERIAL del clip (`at` de 0 a 1 = fracción del tramo de origen que usa), no sobre
el tiempo del montaje: «frena a mitad del clip» sigue siendo a mitad del clip aunque cambie su duración.
"""

from __future__ import annotations

from fractions import Fraction

from .timeline.model import MAX_SPEED, MIN_SPEED, fail

DEFAULT_STEPS = 16
MIN_STEPS, MAX_STEPS = 2, 64
EASES = ("linear", "smooth")
MIN_PIECE_FRAMES = 2


def validate_points(points: object) -> list[tuple[float, float]]:
    """Puntos [{at, speed}] ordenados y comprobados."""
    if not isinstance(points, list) or len(points) < 2:
        raise fail("bad_argument", "Una rampa necesita al menos dos puntos {at, speed}.")
    out: list[tuple[float, float]] = []
    for p in points:
        if not isinstance(p, dict) or "at" not in p or "speed" not in p:
            raise fail("bad_argument", "Cada punto de la rampa necesita «at» (0 a 1) y «speed».")
        at, speed = p["at"], p["speed"]
        if any(isinstance(v, bool) or not isinstance(v, int | float) for v in (at, speed)):
            raise fail("bad_argument", "«at» y «speed» de la rampa deben ser números.")
        if not 0 <= at <= 1:
            raise fail("bad_argument", "«at» debe estar entre 0 y 1 (fracción del material del clip).")
        if not float(MIN_SPEED) <= speed <= float(MAX_SPEED):
            raise fail("bad_speed", f"La velocidad debe estar entre {float(MIN_SPEED):g}× y {float(MAX_SPEED):g}×.")
        out.append((float(at), float(speed)))
    out.sort()
    if any(b[0] - a[0] < 1e-6 for a, b in zip(out, out[1:], strict=False)):
        raise fail("bad_argument", "Dos puntos de la rampa no pueden estar en el mismo lugar.")
    return out


def speed_at(points: list[tuple[float, float]], u: float, ease: str = "linear") -> float:
    """Velocidad en la posición `u` (0–1 del material). Constante antes del primer punto y después del último."""
    if u <= points[0][0]:
        return points[0][1]
    for (a, va), (b, vb) in zip(points, points[1:], strict=False):
        if u <= b:
            f = (u - a) / (b - a)
            if ease == "smooth":
                f = f * f * (3 - 2 * f)
            return va + (vb - va) * f
    return points[-1][1]


def as_fraction(speed: float) -> Fraction:
    value = Fraction(speed).limit_denominator(100)
    return min(MAX_SPEED, max(MIN_SPEED, value))


def piece_speeds(points: list[tuple[float, float]], steps: int, ease: str = "linear") -> list[Fraction]:
    """Velocidad constante de cada uno de los `steps` escalones (la de la mitad de su tramo de material)."""
    return [as_fraction(speed_at(points, (k + 0.5) / steps, ease)) for k in range(steps)]


def layout(span: int, speeds: list[Fraction], frame: int, floor) -> list[tuple[int, int, Fraction]] | None:
    """Reparte `span` flicks de material entre escalones: [(origen relativo, duración en el montaje, velocidad)].

    Cada escalón consume (aprox.) 1/N del material; el origen del siguiente es EXACTAMENTE donde acaba el anterior (sin
    huecos ni repeticiones) y el último se queda con lo que reste. Devuelve None si algún escalón dura menos de
    `MIN_PIECE_FRAMES` fotogramas (hay que usar menos escalones)."""
    n = len(speeds)
    out: list[tuple[int, int, Fraction]] = []
    consumed = 0
    for k, speed in enumerate(speeds):
        want = span - consumed if k == n - 1 else round(span / n)
        duration = floor(int(Fraction(want) / speed))
        if duration < MIN_PIECE_FRAMES * frame:
            return None
        used = int(duration * speed) if k < n - 1 else want
        out.append((consumed, duration, speed))
        consumed += used
    return out


def plan_ramp(
    span: int, points: list[tuple[float, float]], steps: int, ease: str, frame: int, floor
) -> list[tuple[int, int, Fraction]]:
    """Escalones de la rampa; si el clip es demasiado corto para tantos, usa los que quepan (mínimo 2)."""
    for n in range(max(MIN_STEPS, min(MAX_STEPS, steps)), MIN_STEPS - 1, -1):
        planned = layout(span, piece_speeds(points, n, ease), frame, floor)
        if planned is not None:
            return planned
    raise fail("bad_duration", "El clip es demasiado corto para una rampa de velocidad.")
