"""Propuesta de gráficos a partir de la transcripción (Fase 6).

La IA solo PROPONE: busca en lo que se dice un concepto que un gráfico explique mejor (una cifra, una lista de pasos, una
comparación, una presentación, una definición) y sugiere la plantilla con sus parámetros y el momento. El usuario acepta
o rechaza cada propuesta; al aceptarla, el clip queda marcado como `ai_suggested`.

Dos pasos:
1. Detectores deterministas (expresiones regulares en español) encuentran el concepto y extraen los datos con evidencia en
   el texto. Las cifras SIEMPRE salen del texto: el modelo de lenguaje no las inventa.
2. Opcional: el modelo de lenguaje local redacta las etiquetas cortas (título, pasos…) y puede descartar una propuesta
   que no tenga sentido. Su salida está restringida por un JSON Schema y se recorta a lo que cabe en la plantilla.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from vedit_core import timebase as tb

F = tb.FLICKS_PER_SECOND
MAX_SUGGESTIONS = 12
MIN_GAP_S = 4.0
DEFAULT_SECONDS = 5.0

_SENTENCE_END = re.compile(r"[.!?…]+[\"'»”)\]]*$")
_UP = "A-ZÁÉÍÓÚÑ"
_LOW = "a-záéíóúñ"
_NAME = rf"[{_UP}][{_LOW}]+(?:\s+[{_UP}][{_LOW}]+){{0,2}}"


@dataclass
class Sentence:
    text: str
    start: int  # flicks de ORIGEN
    end: int
    index: int = 0


@dataclass
class Candidate:
    kind: str
    template: str
    params: dict
    sentence: Sentence
    confidence: float
    reason: str
    context: str = ""
    fields: dict = field(default_factory=dict)  # etiquetas que el modelo puede redactar → límite de caracteres


def sentences_from_words(words: list[dict]) -> list[Sentence]:
    """Frases de una lista de palabras {text, start, end} (tiempos de origen en flicks)."""
    out: list[Sentence] = []
    buf: list[dict] = []
    for w in words:
        buf.append(w)
        if _SENTENCE_END.search(w["text"].strip()):
            out.append(Sentence(" ".join(x["text"] for x in buf), buf[0]["start"], buf[-1]["end"], len(out)))
            buf = []
    if buf:
        out.append(Sentence(" ".join(x["text"] for x in buf), buf[0]["start"], buf[-1]["end"], len(out)))
    return out


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def _tail(text: str, n: int = 4) -> str:
    """Las primeras `n` palabras de `text`, sin puntuación en los extremos."""
    cleaned = [w.strip("¿?¡!.,;:«»\"'") for w in text.split()]
    return " ".join([w for w in cleaned if w][:n])


# ---- Detectores ---------------------------------------------------------------------------------------------------

_PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(%|por\s*ciento|por\s*cien\b)", re.I)
_MILLIONS = re.compile(r"(\d+(?:[.,]\d+)?)\s*(millones|mil millones|miles)\b", re.I)
_TIMES = re.compile(r"(\d+(?:[.,]\d+)?)\s*(veces)\b", re.I)


def _number(raw: str) -> tuple[float, int]:
    decimals = len(raw.replace(",", ".").split(".")[1]) if re.search(r"[.,]\d", raw) else 0
    return float(raw.replace(",", ".")), min(decimals, 3)


def detect_numbers(s: Sentence, rest: str) -> list[Candidate]:
    for rx, suffix in ((_PERCENT, "%"), (_MILLIONS, None), (_TIMES, " veces")):
        m = rx.search(s.text)
        if not m:
            continue
        value, decimals = _number(m.group(1))
        sfx = suffix
        if sfx is None:
            unit = _fold(m.group(2))
            sfx = " M" if unit == "millones" else (" mil M" if "mil millones" in unit else " mil")
        after = s.text[m.end() :].strip()
        label = _tail(after, 4) or _tail(s.text[: m.start()], 4)[-40:] or "Dato"
        return [
            Candidate(
                "number", "builtin.graphics.counter",
                {"number": value, "decimals": decimals, "suffix": sfx, "label": label[:60]},
                s, 0.85 if suffix == "%" else 0.7,
                f"Se menciona una cifra ({m.group(0).strip()}): un indicador numérico la hace visible.",
                fields={"label": 60},
            )
        ]  # fmt: skip
    return []


_ORDINALS = [("primero", 1), ("segundo", 2), ("tercero", 3)]


def detect_steps(sentences: list[Sentence], i: int) -> list[Candidate]:
    window = sentences[i : i + 6]
    found: dict[int, str] = {}
    for s in window:
        low = _fold(s.text)
        for word, n in _ORDINALS:
            m = re.search(rf"\b{word}\b[,:]?\s*(.*)", low)
            if m and n not in found:
                original = s.text[len(s.text) - len(m.group(1)) :] if m.group(1) else s.text
                found[n] = _tail(original, 4)
    first = _fold(sentences[i].text)
    if len(found) >= 3 and re.search(r"\bprimero\b", first):
        return [
            Candidate(
                "steps", "builtin.graphics.process",
                {"step1": found[1][:30], "step2": found[2][:30], "step3": found[3][:30]},
                sentences[i], 0.7,
                "Se enumeran tres pasos en orden (primero, segundo, tercero): un diagrama de proceso los ordena.",
                context=" ".join(s.text for s in window), fields={"step1": 30, "step2": 30, "step3": 30},
            )
        ]  # fmt: skip
    return []


_COMPARE = [
    re.compile(r"\bantes\b(?P<a>[^.]*?)\b(?:y\s+)?(?:despu[eé]s|ahora)\b(?P<b>[^.]*)", re.I),
    re.compile(r"\bpor un lado\b(?P<a>[^.]*?)\bpor otro(?: lado)?\b(?P<b>[^.]*)", re.I),
    re.compile(r"\b(?:en lugar de|en vez de|frente a|versus|contra)\b", re.I),
]


def detect_compare(s: Sentence, rest: str) -> list[Candidate]:
    m = _COMPARE[0].search(s.text)
    labels = ("Antes", "Después")
    if not m:
        m = _COMPARE[1].search(s.text)
        labels = ("Por un lado", "Por otro lado")
    if not m or not m.groupdict().get("a") or not m.groupdict().get("b"):
        return []
    left, right = _tail(m.group("a"), 4), _tail(m.group("b"), 4)
    if not left or not right:
        return []
    return [
        Candidate(
            "compare", "builtin.graphics.compare",
            {"left_title": labels[0], "left_text": left[:100], "right_title": labels[1], "right_text": right[:100]},
            s, 0.6, "La frase contrapone dos situaciones: una comparativa las pone lado a lado.",
            fields={"left_text": 100, "right_text": 100},
        )
    ]  # fmt: skip


_INTRO = re.compile(rf"\b(?:me llamo|mi nombre es|soy)\s+(?P<name>{_NAME})", re.U)
_NOT_NAMES = {"Yo", "Muy", "Un", "Una", "El", "La"}


def detect_intro(s: Sentence, rest: str) -> list[Candidate]:
    m = _INTRO.search(s.text)
    if not m:
        return []
    name = m.group("name").strip()
    if name.split()[0] in _NOT_NAMES or not 3 <= len(name) <= 50:
        return []
    return [
        Candidate(
            "intro", "builtin.graphics.lower-third", {"name": name, "role": "Presentación"}, s, 0.7,
            f"Alguien se presenta («{name}»): un rótulo con su nombre ayuda a identificarlo.",
            fields={"role": 70},
        )
    ]  # fmt: skip


_DEFINITION = re.compile(
    rf"(?P<term>[{_LOW}{_UP}][\w{_LOW}{_UP} ]{{2,40}}?)\s+(?:se llama|se define como|significa|se conoce como)\s+(?P<def>[^.]+)",
    re.U | re.I,
)


def detect_definition(s: Sentence, rest: str) -> list[Candidate]:
    m = _DEFINITION.search(s.text)
    if not m:
        return []
    term, definition = _tail(m.group("term"), 5), m.group("def").strip().rstrip(".")
    if not term or len(definition) < 8:
        return []
    return [
        Candidate(
            "definition", "builtin.graphics.card", {"title": term[:50], "body": definition[:160]}, s, 0.55,
            "Se define un concepto: una tarjeta con la definición ayuda a retenerlo.",
            fields={"title": 50, "body": 160},
        )
    ]  # fmt: skip


_KEY = re.compile(r"\b(?:lo m[aá]s importante|la clave|lo fundamental|recuerda|ojo)\b[:,]?\s*(?P<phrase>[^.]+)", re.I)


def detect_key_phrase(s: Sentence, rest: str) -> list[Candidate]:
    m = _KEY.search(s.text)
    if not m:
        return []
    phrase = _tail(m.group("phrase"), 8)
    if len(phrase) < 6:
        return []
    return [
        Candidate(
            "highlight", "builtin.graphics.highlight", {"text": phrase[:80]}, s, 0.45,
            "Se subraya una idea clave («lo más importante», «la clave»…): se puede resaltar en pantalla.",
            fields={"text": 80},
        )
    ]  # fmt: skip


SENTENCE_DETECTORS: list[Callable[[Sentence, str], list[Candidate]]] = [
    detect_numbers,
    detect_intro,
    detect_compare,
    detect_definition,
    detect_key_phrase,
]


def find_candidates(sentences: list[Sentence]) -> list[Candidate]:
    found: list[Candidate] = []
    for i, s in enumerate(sentences):
        context = " ".join(x.text for x in sentences[max(0, i - 1) : i + 2])
        for detect in SENTENCE_DETECTORS:
            for c in detect(s, context):
                c.context = c.context or context
                found.append(c)
        for c in detect_steps(sentences, i):
            found.append(c)
    return found


def select(candidates: list[Candidate], timeline_start: Callable[[Sentence], float | None]) -> list[Candidate]:
    """Las mejores propuestas, separadas al menos MIN_GAP_S entre sí (y solo las que están en el montaje)."""
    ranked = sorted(candidates, key=lambda c: -c.confidence)
    chosen: list[tuple[float, Candidate]] = []
    for c in ranked:
        t = timeline_start(c.sentence)
        if t is None:
            continue
        if any(abs(t - other) < MIN_GAP_S for other, _ in chosen):
            continue
        chosen.append((t, c))
        if len(chosen) >= MAX_SUGGESTIONS:
            break
    return [c for _, c in sorted(chosen, key=lambda x: x[0])]


# ---- Modelo de lenguaje ---------------------------------------------------------------------------------------------

REFINE_SYSTEM = """Eres un editor de video que prepara gráficos en pantalla para un video en español de México.
Recibes un fragmento de la transcripción y el gráfico propuesto. Escribe las etiquetas del gráfico con las palabras
justas y fieles a lo que se dice (sin inventar cifras ni datos) y decide si el gráfico ayuda de verdad al espectador.
- Etiquetas cortas: máximo el número de caracteres indicado por campo.
- No cambies cifras ni nombres propios.
- `keep=false` si el gráfico no aporta (por ejemplo, la cifra es incidental)."""


def refine_schema(fields: dict[str, int]) -> dict:
    return {
        "type": "object",
        "properties": {
            "keep": {"type": "boolean"},
            "reason": {"type": "string"},
            **{k: {"type": "string"} for k in fields},
        },
        "required": ["keep", "reason", *fields],
        "additionalProperties": False,
    }


def refine(candidate: Candidate, provider) -> dict:
    """Pide al modelo las etiquetas del gráfico. Devuelve {keep, reason, params}; los textos se recortan a su límite."""
    limits = ", ".join(f"{k} (máx. {n} caracteres)" for k, n in candidate.fields.items())
    user = (
        f"Fragmento: «{candidate.context}»\nGráfico: {candidate.template.rsplit('.', 1)[-1]}\n"
        f"Datos actuales: {candidate.params}\nCampos a redactar: {limits}"
    )
    res = provider.chat_json(REFINE_SYSTEM, user, refine_schema(candidate.fields), name="grafico", max_tokens=300)
    params = dict(candidate.params)
    for key, limit in candidate.fields.items():
        value = str(res.get(key, "")).strip()
        if value:
            params[key] = value[:limit]
    return {"keep": bool(res.get("keep", True)), "reason": str(res.get("reason", "")).strip()[:200], "params": params}


def numbers_in(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


def new_id() -> str:
    return uuid.uuid4().hex[:12]
