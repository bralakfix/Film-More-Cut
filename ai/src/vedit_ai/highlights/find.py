"""Momentos destacados de un video hablado (Fase 9c; tramos, duración y solapes en la etapa 2 del plan A–H).

Sin ver la imagen (no hay modelo de visión): se combinan señales del AUDIO y de lo que SE DICE.
- Volumen de la voz frente al habitual del propio video (solo mientras se habla), ritmo del habla y exclamaciones: «emoción».
- Importancia del contenido de cada tramo: heurística sin modelo o, si se pide, el modelo de lenguaje local.
Cada tramo propuesto trae su puntuación, el texto y los motivos. La puntuación es una heurística: NO está validada contra
una selección humana; en videos con música o efectos fuertes (juegos) el volumen puede confundirse con el de la voz.

Reglas de la etapa 2 (docs/plan-modulos-A-H/ETAPA2-DESTACADOS.md):
- Solo se analiza dentro de los TRAMOS pedidos (tiempo del medio). La línea base se calcula con todos los tramos juntos y
  el suavizado, por tramo, sin cruzar huecos. Ningún momento sale de su tramo.
- Cada momento dura L (5 s–5 min) con un margen [máx(5 s, 0,75·L), mín(5 min, 1,25·L)]; sus bordes se mueven, dentro de
  una tolerancia, a un inicio/fin de frase (con subtítulos) o al segundo más tranquilo (sin ellos; NO es silencio real).
- Los intervalos FINALES nunca se solapan: si dos se pisan, el corte va al punto más tranquilo (o fin de frase) de la zona
  compartida; si eso deja uno por debajo de 5 s, se descarta el de menor puntuación.
- El audio se lee por trozos (≤ 10 min) que se reducen a su volumen por segundo y se descartan al momento.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np

from vedit_ai.analysis import Transcript
from vedit_ai.versions.generate import split_sentences
from vedit_ai.versions.scoring import heuristic_score, rate_with_llm
from vedit_core import timebase as tb
from vedit_core.errors import VeditError

F = tb.FLICKS_PER_SECOND
SR = 16000
BIN_S = 1.0  # resolución de las señales
SMOOTH_BINS = 9  # suavizado de la «emoción» (segundos)
LEN_MIN_S, LEN_MAX_S, DEFAULT_LEN_S = 5.0, 300.0, 30.0
MAX_TOP = 80
MAX_RANGES = 50
MIN_RANGE_S = 5.0
MIN_TOTAL_S = 20.0  # por debajo, la comparación con lo «habitual» no tiene datos suficientes
CANDIDATES_PER_PICK = 3  # candidatas por cada momento pedido
LLM_MAX_CANDIDATES = 120  # con el modelo de lenguaje: 120 textos = 10 llamadas de 12
LLM_TEXT_CHARS = 700  # lo que el modelo lee de cada momento (rate_with_llm)
CHUNK_S = 600  # el audio se lee en trozos de hasta 10 min
QUIET_PERCENTILE = 40  # «tranquilo»: por debajo del percentil 40 del volumen dentro de los tramos
INTENSITY_FLOOR = 0.15  # por debajo, ningún tramo destaca de verdad
W_EXCITE, W_CONTENT = 0.6, 0.4
EMPHASIS = re.compile(r"[¡!]")
EPS = 1e-6

Progress = Callable[[float, str | None], None]
Reader = Callable[[float, float], np.ndarray]  # (inicio s, duración s) → muestras mono a SR


@dataclass
class Highlight:
    start: int  # flicks, tiempo de origen
    end: int
    score: float  # 0–1
    excitement: float
    content: float
    text: str
    reasons: list[str] = field(default_factory=list)
    center: int = 0  # flicks: el pico de intensidad alrededor del que se recalcula
    length_s: float = DEFAULT_LEN_S  # duración pedida
    range_index: int = 0  # tramo (de la lista normalizada) al que pertenece
    adjust: list[str] = field(default_factory=list)  # cómo se ajustó (tramo corto, recortado por un vecino…)


# ---- Validación ----------------------------------------------------------------------------------------------------
def validate_top(top: int) -> None:
    if not isinstance(top, int) or not 1 <= top <= MAX_TOP:
        raise VeditError("highlights.bad_top", f"Se pueden pedir entre 1 y {MAX_TOP} momentos destacados.")


def validate_length(length_s: float) -> float:
    try:
        value = float(length_s)
    except (TypeError, ValueError) as exc:
        raise VeditError("highlights.bad_length", "La duración debe ser un número de segundos.") from exc
    if not LEN_MIN_S <= value <= LEN_MAX_S or math.isnan(value):
        raise VeditError("highlights.bad_length", "Cada momento debe durar entre 5 segundos y 5 minutos.")
    return value


def length_bounds(length_s: float) -> tuple[float, float]:
    """Margen de la duración final: [máx(5 s, 0,75·L), mín(5 min, 1,25·L)]."""
    return max(LEN_MIN_S, 0.75 * length_s), min(LEN_MAX_S, 1.25 * length_s)


def tolerance(length_s: float) -> float:
    """Cuánto se puede mover un borde para caer en un fin de frase o un segundo tranquilo."""
    return min(30.0, max(2.0, 0.25 * length_s))


def _fmt(seconds: float) -> str:
    return f"{seconds:.1f}".rstrip("0").rstrip(".").replace(".", ",") + " s"


def normalize_ranges(
    ranges: Sequence[Sequence[float]] | None, duration: float, per_second: float = 1.0
) -> list[tuple[float, float]]:
    """Tramos validados, ordenados y con los contiguos unidos, en las MISMAS unidades que se dieron (`per_second`
    unidades por segundo: 1 para segundos, F para flicks). Sin tramos = el medio entero. Los solapados se rechazan."""
    eps = 1e-3 * per_second  # 1 ms
    if not ranges:
        if duration < MIN_TOTAL_S * per_second - eps:
            raise VeditError("highlights.too_short", "El medio es demasiado corto para buscar momentos destacados.")
        return [(0.0, float(duration))]
    if len(ranges) > MAX_RANGES:
        raise VeditError("highlights.too_many_ranges", f"Se pueden analizar como mucho {MAX_RANGES} tramos.")
    items: list[tuple[float, float, int]] = []
    for i, r in enumerate(ranges, start=1):
        try:
            a, b = float(r[0]), float(r[1])
        except (TypeError, ValueError, IndexError) as exc:
            raise VeditError("highlights.bad_range", f"El tramo {i} debe tener inicio y fin.") from exc
        if not (0 <= a < b <= duration + eps) or math.isnan(a) or math.isnan(b):
            raise VeditError("highlights.bad_range", f"El tramo {i} debe estar dentro del medio y empezar antes de acabar.")
        if b - a < MIN_RANGE_S * per_second - eps:
            raise VeditError("highlights.range_too_short", f"El tramo {i} dura menos de 5 s.")
        items.append((a, min(b, float(duration)), i))
    items.sort()
    for (_a1, b1, i1), (a2, _b2, i2) in zip(items, items[1:], strict=False):
        if a2 < b1 - eps:
            raise VeditError("highlights.ranges_overlap", f"El tramo {i2} pisa el tramo {i1}: corrígelos para que no se solapen.")
    merged: list[tuple[float, float]] = []
    for a, b, _i in items:
        if merged and a <= merged[-1][1] + eps:  # contiguos: se unen (la lista normalizada se devuelve)
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    total = sum(b - a for a, b in merged)
    if total < MIN_TOTAL_S * per_second - eps:
        raise VeditError(
            "highlights.too_short",
            f"Los tramos suman {_fmt(total / per_second)}: hacen falta al menos 20 s para comparar.",
        )
    return merged


# ---- Señales por segundo ---------------------------------------------------------------------------------------------
def _z(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Desviación respecto a lo habitual (mediana y MAD) de los puntos con `mask`; 0 donde no hay dato."""
    out = np.zeros_like(values, dtype=float)
    if mask.sum() < 5:
        return out
    base = values[mask]
    med = float(np.median(base))
    mad = float(np.median(np.abs(base - med))) * 1.4826 or float(np.std(base)) or 1.0
    out[mask] = (values[mask] - med) / mad
    return out


def _smooth(x: np.ndarray, n: int) -> np.ndarray:
    return np.convolve(x, np.ones(n) / n, mode="same") if n > 1 else x


def _segments(inside: np.ndarray) -> list[tuple[int, int]]:
    """Tramos contiguos de segundos analizados [b0, b1)."""
    segs: list[tuple[int, int]] = []
    start = None
    for k, v in enumerate(inside):
        if v and start is None:
            start = k
        elif not v and start is not None:
            segs.append((start, k))
            start = None
    if start is not None:
        segs.append((start, len(inside)))
    return segs


def _smooth_in(x: np.ndarray, segs: list[tuple[int, int]], n: int) -> np.ndarray:
    """Suavizado SIN cruzar los huecos entre tramos."""
    out = np.zeros_like(x, dtype=float)
    for b0, b1 in segs:
        out[b0:b1] = _smooth(x[b0:b1].astype(float), n)
    return out


MAX_WORD_CHARS = 20  # Whisper inventa «palabras» enormes («Uyuyuyuy…», «¡¡¡¡…») sobre ruido: no son habla
MAX_RUN = 3  # y repite la misma palabra decenas de veces: se cuentan como mucho 3 seguidas


def usable_words(tr: Transcript) -> list:
    """Palabras que sirven como señal de habla: sin «palabras» absurdamente largas ni repeticiones en bucle."""
    out = []
    run = 0
    previous = None
    for w in tr.words:
        if len(w.text) > MAX_WORD_CHARS or not any(ch.isalnum() for ch in w.text):
            continue
        run = run + 1 if w.norm == previous else 1
        previous = w.norm
        if run > MAX_RUN:
            continue
        out.append(w)
    return out


def measure_levels(
    duration_s: float, ranges_s: list[tuple[float, float]], read: Reader, check: Callable[[], None] = lambda: None
) -> tuple[np.ndarray, np.ndarray]:
    """Volumen (dB) de cada segundo dentro de los tramos y la máscara de segundos analizados. Cada trozo de audio se
    reduce a su RMS por segundo y se descarta: la memoria no crece con la duración del medio."""
    n = max(1, int(math.ceil(duration_s / BIN_S)))
    rms_db = np.full(n, -90.0)
    inside = np.zeros(n, dtype=bool)
    per = int(SR * BIN_S)
    for a, b in ranges_s:
        b0, b1 = int(math.floor(a)), min(n, int(math.ceil(b)))
        inside[b0:b1] = True
        c = b0
        while c < b1:
            dur = min(CHUNK_S, b1 - c)
            x = np.asarray(read(float(c), float(dur)), dtype=np.float32).reshape(-1)
            usable = min(dur, len(x) // per)
            if usable:
                frames = x[: usable * per].reshape(usable, per)
                power = np.einsum("ij,ij->i", frames, frames) / per
                rms_db[c : c + usable] = 20 * np.log10(np.sqrt(power.astype(np.float64)) + 1e-9)
            del x
            c += dur
            check()
    return rms_db, inside


def _features(rms_db: np.ndarray, inside: np.ndarray, tr: Transcript | None) -> dict:
    n = len(rms_db)
    words_per_s = np.zeros(n)
    marks = np.zeros(n)
    if tr is not None:
        for w in usable_words(tr):
            b = min(n - 1, int(w.start / F / BIN_S))
            if inside[b]:
                words_per_s[b] += 1
                if EMPHASIS.search(w.text):
                    marks[b] += 1
    quiet_db = float(np.percentile(rms_db[inside], QUIET_PERCENTILE)) if inside.any() else -90.0
    speaking = (words_per_s > 0) & inside if tr is not None else (rms_db > quiet_db) & inside
    return {
        "rms_db": rms_db, "rate": words_per_s, "marks": marks, "speaking": speaking, "n": n, "inside": inside,
        "segments": _segments(inside), "quiet_db": quiet_db,
    }  # fmt: skip


def bin_features(samples: np.ndarray, tr: Transcript | None, duration_s: float) -> dict:
    """Señales por segundo del medio ENTERO: volumen de la voz (dB), palabras por segundo y exclamaciones."""
    rms_db, inside = measure_levels(duration_s, [(0.0, duration_s)], _array_reader(samples))
    return _features(rms_db, inside, tr)


def excitement_curve(feat: dict) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    speaking = feat["speaking"]
    segs = feat.get("segments") or [(0, feat["n"])]
    inside = feat.get("inside", np.ones(feat["n"], dtype=bool))
    z_loud = _z(feat["rms_db"], speaking)
    rate = _smooth_in(feat["rate"], segs, 5)
    z_rate = _z(rate, speaking)
    emph = np.minimum(1.0, _smooth_in(feat["marks"], segs, 5) * 5)
    raw = 0.55 * np.clip(z_loud, -1, 4) + 0.3 * np.clip(z_rate, -1, 4) + 0.15 * emph * 3
    raw[~speaking] = np.minimum(raw[~speaking], 0)
    curve = _smooth_in(raw, segs, SMOOTH_BINS)
    curve[~inside] = -np.inf
    return curve, {"loud": z_loud, "rate": z_rate, "emph": emph}


def _array_reader(samples: np.ndarray) -> Reader:
    return lambda start, dur: samples[int(start * SR) : int((start + dur) * SR)]


# ---- Señales guardadas (para recalcular sin volver a leer el audio) ----------------------------------------------
@dataclass
class Signals:
    rms_db: np.ndarray | None  # None: búsqueda antigua, sin señales
    inside: np.ndarray | None
    quiet_db: float

    def to_json(self) -> dict:
        assert self.rms_db is not None and self.inside is not None
        spans = [[b0, [int(round(v)) for v in self.rms_db[b0:b1]]] for b0, b1 in _segments(self.inside)]
        return {"bin_s": BIN_S, "quiet_db": round(self.quiet_db, 2), "spans": spans}

    @classmethod
    def from_json(cls, data: dict | None, duration_s: float) -> Signals:
        if not data or not data.get("spans"):
            return cls(None, None, -90.0)
        n = max(1, int(math.ceil(duration_s / BIN_S)))
        rms = np.full(n, -90.0)
        inside = np.zeros(n, dtype=bool)
        for b0, values in data["spans"]:
            b1 = min(n, b0 + len(values))
            rms[b0:b1] = values[: b1 - b0]
            inside[b0:b1] = True
        return cls(rms, inside, float(data.get("quiet_db", -90.0)))

    def quiet_points(self) -> list[float]:
        """Centros de los segundos tranquilos (s)."""
        if self.rms_db is None or self.inside is None:
            return []
        ks = np.flatnonzero(self.inside & (self.rms_db <= self.quiet_db))
        return [(k + 0.5) * BIN_S for k in ks]

    def quietest(self, lo: float, hi: float) -> float | None:
        """Centro del segundo más tranquilo dentro de [lo, hi], o None sin señales."""
        if self.rms_db is None or self.inside is None:
            return None
        k0, k1 = max(0, int(math.floor(lo / BIN_S))), min(len(self.rms_db), int(math.ceil(hi / BIN_S)))
        ks = [k for k in range(k0, k1) if self.inside[k] and lo - EPS <= (k + 0.5) * BIN_S <= hi + EPS]
        if not ks:
            return None
        return (min(ks, key=lambda k: self.rms_db[k]) + 0.5) * BIN_S


def sentence_bounds(tr: Transcript | None) -> tuple[list[float], list[float]]:
    """Inicios y finales de frase (s); vacíos sin subtítulos."""
    if tr is None:
        return [], []
    sentences = split_sentences(tr)
    return [s[0] / F for s in sentences], [s[1] / F for s in sentences]


# ---- Bordes y solapes ------------------------------------------------------------------------------------------------
def _snap(x: float, points: list[float], tol: float, lo_lim: float, hi_lim: float) -> float:
    near = [p for p in points if abs(p - x) <= tol + EPS and lo_lim - EPS <= p <= hi_lim + EPS]
    return min(near, key=lambda p: abs(p - x)) if near else x


def fit_window(
    center: float, length_s: float, lo_lim: float, hi_lim: float, starts: list[float], ends: list[float],
    quiet: list[float], *, neighbor: bool = False,
) -> tuple[float, float, list[str]]:
    """Intervalo (s) de un momento de duración `length_s` alrededor de `center`, sin salir de [lo_lim, hi_lim], con los
    bordes en fin de frase (si hay `starts`/`ends`) o en un segundo tranquilo (`quiet`), y dentro del margen.
    `neighbor`: los límites vienen de las fronteras con otros momentos (no del tramo), para la nota."""
    mn, mx = length_bounds(length_s)
    notes: list[str] = []
    if hi_lim - lo_lim <= mn + EPS:
        if hi_lim - lo_lim < length_s - EPS:
            notes.append(
                f"Entre sus vecinos solo hay {_fmt(hi_lim - lo_lim)}: el momento ocupa ese hueco."
                if neighbor
                else f"El tramo dura {_fmt(hi_lim - lo_lim)}, menos que lo pedido: el momento lo ocupa entero."
            )
        return lo_lim, hi_lim, notes
    center = min(max(center, lo_lim), hi_lim)
    lo, hi = center - length_s / 2, center + length_s / 2
    if lo < lo_lim:
        hi, lo = hi + (lo_lim - lo), lo_lim
    if hi > hi_lim:
        lo, hi = lo - (hi - hi_lim), hi_lim
    lo, hi = max(lo, lo_lim), min(hi, hi_lim)
    tol = tolerance(length_s)
    lo = _snap(lo, starts if starts else quiet, tol, lo_lim, center)
    hi = _snap(hi, ends if ends else quiet, tol, center, hi_lim)
    d = hi - lo
    if d > mx + EPS:  # se recoge hacia el centro, en proporción a lo que se alejó cada lado
        lo, hi = center - (center - lo) * mx / d, center + (hi - center) * mx / d
    elif d < mn - EPS:
        need = mn - d
        lo, hi = max(lo_lim, lo - need / 2), min(hi_lim, hi + need / 2)
        if hi - lo < mn - EPS:
            hi = min(hi_lim, lo + mn)
            lo = max(lo_lim, hi - mn)
    return lo, hi, notes


def cut_point(lo: float, hi: float, ends: list[float], signals: Signals) -> float:
    """Dónde partir una zona compartida [lo, hi]: un fin de frase (el más cercano al centro de la zona), o el segundo
    más tranquilo, o (sin señales) el punto medio."""
    mid = (lo + hi) / 2
    inside_ends = [e for e in ends if lo - EPS <= e <= hi + EPS]
    if inside_ends:
        return min(inside_ends, key=lambda e: abs(e - mid))
    q = signals.quietest(lo, hi)
    return q if q is not None else mid


def space_out(scored: list[tuple[float, float, object]], length_s: float) -> tuple[list[object], list[object]]:
    """Selección voraz por puntuación: (centro s, puntuación, clave) → (quedan, descartados), con los centros que quedan
    separados al menos `length_s` (si no, no caben momentos de esa duración sin pisarse)."""
    kept: list[tuple[float, object]] = []
    dropped: list[object] = []
    for c, _score, key in sorted(scored, key=lambda x: x[1], reverse=True):
        if all(abs(c - k) >= length_s - EPS for k, _ in kept):
            kept.append((c, key))
        else:
            dropped.append(key)
    return [k for _, k in kept], dropped


def fit_many(
    entries: list[tuple[float, float, float]], length_s: float, starts: list[float], ends: list[float],
    signals: Signals,
) -> list[tuple[float, float, list[str]]]:
    """Intervalos de varios momentos [(centro, límite inferior del tramo, límite superior)] que NO se pisan: entre cada
    par de centros vecinos se fija antes una frontera (fin de frase o segundo más tranquilo) en
    [c_prev + mn/2, c − mn/2], y ningún momento la cruza. Con centros separados al menos L, cada uno tiene sitio para
    el mínimo del margen. Devuelve en el MISMO orden que `entries`."""
    mn, _mx = length_bounds(length_s)
    quiet = signals.quiet_points()
    order = sorted(range(len(entries)), key=lambda i: entries[i][0])
    bounds: list[float] = []
    for i, j in zip(order, order[1:], strict=False):
        c0, c1 = entries[i][0], entries[j][0]
        lo, hi = c0 + mn / 2, c1 - mn / 2
        bounds.append(cut_point(lo, hi, ends, signals) if lo <= hi else (c0 + c1) / 2)
    out: list[tuple[float, float, list[str]] | None] = [None] * len(entries)
    for pos, i in enumerate(order):
        c, lo_lim, hi_lim = entries[i]
        nb_lo = bounds[pos - 1] if pos > 0 else -math.inf
        nb_hi = bounds[pos] if pos < len(bounds) else math.inf
        lo, hi, notes = fit_window(c, length_s, lo_lim, hi_lim, starts, ends, quiet)
        if lo < nb_lo - EPS or hi > nb_hi + EPS:
            lo, hi, notes = fit_window(
                c, length_s, max(lo_lim, nb_lo), min(hi_lim, nb_hi), starts, ends, quiet,
                neighbor=max(lo_lim, nb_lo) == nb_lo or min(hi_lim, nb_hi) == nb_hi,
            )  # fmt: skip
            notes.append("Ajustado para no pisar a un momento vecino.")
        out[i] = (lo, hi, notes)
    return [x for x in out if x is not None]


@dataclass
class Span:
    """Intervalo de trabajo (s) de un momento mientras se ajusta."""

    lo: float
    hi: float
    center: float
    score: float
    key: object = None
    notes: list[str] = field(default_factory=list)


def resolve_overlaps(spans: list[Span], ends: list[float], signals: Signals) -> tuple[list[Span], list[Span]]:
    """Corta los intervalos que se pisan en el punto más tranquilo (o fin de frase) de la zona compartida, sin pasar los
    centros. Si un corte deja uno por debajo de 5 s, se descarta el de menor puntuación. Devuelve (quedan, descartados)."""
    kept = sorted(spans, key=lambda s: s.lo)
    dropped: list[Span] = []
    changed = True
    while changed:
        changed = False
        kept.sort(key=lambda s: s.lo)
        for a, b in zip(kept, kept[1:], strict=False):
            if a.hi <= b.lo + EPS:
                continue
            z0, z1 = max(b.lo, min(a.center, b.center)), min(a.hi, max(a.center, b.center))
            cut = cut_point(z0, z1, ends, signals) if z0 < z1 else (a.center + b.center) / 2
            a.hi, b.lo = cut, cut
            for s in (a, b):
                note = "Recortado para no pisar otro momento."
                if note not in s.notes:
                    s.notes.append(note)
            if a.hi - a.lo < LEN_MIN_S - EPS or b.hi - b.lo < LEN_MIN_S - EPS:
                loser = a if a.score < b.score else b
                kept.remove(loser)
                dropped.append(loser)
                changed = True
                break
    return kept, dropped


# ---- Texto para el modelo ------------------------------------------------------------------------------------------
def llm_text(text: str, limit: int = LLM_TEXT_CHARS) -> str:
    """Lo que lee el modelo: el texto entero si cabe; si no, principio, mitad y final (un tercio del límite cada uno),
    para que en un momento de varios minutos no vea solo el principio."""
    if len(text) <= limit:
        return text
    part = (limit - 6) // 3  # los dos separadores « … » ocupan 6 caracteres
    mid = len(text) // 2
    return f"{text[:part]} … {text[mid - part // 2 : mid - part // 2 + part]} … {text[-part:]}"


# ---- Análisis ------------------------------------------------------------------------------------------------------
@dataclass
class Analysis:
    highlights: list[Highlight]  # de mayor a menor puntuación
    notes: list[str]
    ranges: list[tuple[float, float]]  # s, normalizados
    signals: Signals
    candidates: int


def _reasons(feat: dict, parts: dict, lo: float, hi: float, cont: float, has_tr: bool) -> list[str]:
    lo_b, hi_b = int(lo / BIN_S), max(int(lo / BIN_S) + 1, int(math.ceil(hi / BIN_S)))
    sel = feat["speaking"][lo_b:hi_b]
    reasons = []
    loud = float(np.mean(feat["rms_db"][lo_b:hi_b][sel])) if sel.any() else None
    base = float(np.median(feat["rms_db"][feat["speaking"]])) if feat["speaking"].any() else None
    if loud is not None and base is not None and loud - base >= 1.5:
        reasons.append(f"voz {loud - base:.1f} dB más fuerte de lo habitual")
    if hi_b > lo_b and float(np.max(parts["rate"][lo_b:hi_b])) > 1.0:
        reasons.append("habla más rápido de lo habitual")
    if hi_b > lo_b and float(np.max(feat["marks"][lo_b:hi_b])) > 0:
        reasons.append("exclamaciones")
    if has_tr and cont >= 0.6:
        reasons.append("lo que dice tiene contenido")
    return reasons or ["pico de intensidad"]


def analyze(
    tr: Transcript | None,
    duration_s: float,
    read: Reader,
    *,
    top: int = 10,
    length_s: float = DEFAULT_LEN_S,
    ranges_s: list[tuple[float, float]] | None = None,
    provider=None,
    progress: Progress = lambda _f, _m=None: None,
    check: Callable[[], None] = lambda: None,
) -> Analysis:
    validate_top(top)
    length_s = validate_length(length_s)
    ranges = normalize_ranges(ranges_s, duration_s)
    notes: list[str] = []
    if tr is None:
        notes.append("Sin subtítulos: se usó solo el audio (volumen), así que no se valora lo que se dice.")
        notes.append(
            "Sin subtítulos, los bordes se ajustan a los segundos más tranquilos, que no son necesariamente silencio "
            "(en un video con música o efectos pueden tener sonido)."
        )
    progress(0.05, "Midiendo el audio…")
    rms_db, inside = measure_levels(duration_s, ranges, read, check)
    feat = _features(rms_db, inside, tr)
    signals = Signals(rms_db, inside, feat["quiet_db"])
    curve, parts = excitement_curve(feat)
    check()
    starts, ends = sentence_bounds(tr)
    quiet = signals.quiet_points()

    capacity = sum(max(1, int((b - a + EPS) // length_s)) for a, b in ranges)
    if top > capacity:
        notes.append(f"Solo caben {capacity} de los {top} pedidos con {_fmt(length_s)} por momento en lo analizado.")
    use_llm = provider is not None and tr is not None
    wanted = CANDIDATES_PER_PICK * top
    if use_llm:
        wanted = min(wanted, LLM_MAX_CANDIDATES)
        if wanted < CANDIDATES_PER_PICK * top:
            notes.append(
                f"Con el modelo de lenguaje se valoran como mucho {LLM_MAX_CANDIDATES} candidatos: "
                f"menos de {CANDIDATES_PER_PICK} por momento pedido."
            )

    # Picos de la curva, separados al menos L entre sí (centros en el medio de cada segundo).
    chosen: list[int] = []
    for b in np.argsort(curve)[::-1]:
        b = int(b)
        if not np.isfinite(curve[b]) or curve[b] <= INTENSITY_FLOOR:
            break
        c = (b + 0.5) * BIN_S
        if all(abs(c - (o + 0.5) * BIN_S) >= length_s - EPS for o in chosen):
            chosen.append(b)
        if len(chosen) >= wanted:
            break
    if not chosen:
        notes.append("No se encontró ningún tramo claramente más intenso que el resto.")
        return Analysis([], notes, ranges, signals, 0)
    top_curve = max(float(curve[chosen[0]]), 1e-6)

    def range_of(c: float) -> int:
        return next((i for i, (a, b) in enumerate(ranges) if a - EPS <= c <= b + EPS), 0)

    clean = usable_words(tr) if tr is not None else []

    def words_in(lo: float, hi: float) -> list[str]:
        return [w.text for w in clean if lo * F <= w.start < hi * F]

    cands = []
    for b in chosen:
        c = (b + 0.5) * BIN_S
        ri = range_of(c)
        lo, hi, wnotes = fit_window(c, length_s, ranges[ri][0], ranges[ri][1], starts, ends, quiet)
        words = words_in(lo, hi)
        cands.append({"b": b, "c": c, "ri": ri, "lo": lo, "hi": hi, "notes": wnotes, "text": " ".join(words),
                      "content": heuristic_score(words) if words else 0.0})  # fmt: skip
    method = "heurística"
    if use_llm:
        progress(0.3, "Valorando lo que se dice con el modelo de lenguaje…")
        rated = rate_with_llm(
            provider, [llm_text(x["text"]) or "(sin texto)" for x in cands], lambda f, m=None: progress(0.3 + 0.6 * f, m)
        )
        for x, r in zip(cands, rated, strict=True):
            if r is not None:
                x["content"] = r / 5.0
        method = "modelo de lenguaje"
    elif tr is not None:
        notes.append("El contenido se valoró con una heurística (sin el modelo de lenguaje).")
    notes.append(f"Contenido valorado con: {method}.")
    check()

    for x in cands:
        x["exc"] = float(np.clip(curve[x["b"]] / top_curve, 0, 1))
        x["score"] = W_EXCITE * x["exc"] + W_CONTENT * float(x["content"]) if tr is not None else x["exc"]
    picked = sorted(cands, key=lambda x: x["score"], reverse=True)[:top]
    if len(chosen) < top:
        notes.append(f"Solo {len(chosen)} tramos destacan claramente sobre el resto (se pidieron {top}).")

    # Intervalos finales: fronteras entre vecinos ANTES de ajustar los bordes (nunca se pisan); `resolve_overlaps`
    # queda como red de seguridad.
    fitted = fit_many([(x["c"], *ranges[x["ri"]]) for x in picked], length_s, starts, ends, signals)
    spans = [Span(lo, hi, x["c"], x["score"], key=x, notes=wn) for x, (lo, hi, wn) in zip(picked, fitted, strict=True)]
    kept, dropped = resolve_overlaps(spans, ends, signals)
    if dropped:
        notes.append(
            f"Se descartaron {len(dropped)} momentos que se pisaban con otros más destacados y quedaban por debajo de 5 s."
        )

    results: list[Highlight] = []
    mn, _mx = length_bounds(length_s)
    for s in kept:
        x = s.key
        words = words_in(s.lo, s.hi)
        text = " ".join(words)
        adjust = list(s.notes)
        if s.hi - s.lo < mn - EPS and not any("ocupa entero" in n for n in adjust):
            adjust.append(f"Dura {_fmt(s.hi - s.lo)}: menos que el margen ({_fmt(mn)}) por no pisar a un vecino.")
        results.append(
            Highlight(
                int(round(s.lo * F)), int(round(s.hi * F)), round(x["score"], 3), round(x["exc"], 3),
                round(float(x["content"]), 3), text[:240], _reasons(feat, parts, s.lo, s.hi, float(x["content"]), tr is not None),
                center=int(round(x["c"] * F)), length_s=length_s, range_index=x["ri"], adjust=adjust,
            )
        )  # fmt: skip
    results.sort(key=lambda h: h.score, reverse=True)
    progress(1.0, None)
    return Analysis(results, notes, ranges, signals, len(cands))


def find_highlights(
    samples: np.ndarray,
    tr: Transcript | None,
    duration_s: float,
    top: int = 10,
    provider=None,
    progress: Progress = lambda _f, _m=None: None,
    check: Callable[[], None] = lambda: None,
    *,
    length_s: float = DEFAULT_LEN_S,
    ranges_s: list[tuple[float, float]] | None = None,
) -> tuple[list[Highlight], list[str]]:
    """Los `top` momentos más destacados (en orden de puntuación) y las notas sobre cómo se calcularon."""
    result = analyze(
        tr, duration_s, _array_reader(samples), top=top, length_s=length_s, ranges_s=ranges_s, provider=provider,
        progress=progress, check=check,
    )  # fmt: skip
    return result.highlights, result.notes
