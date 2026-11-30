"""Corrección de subtítulos con el modelo de lenguaje local (Fase 10b).

El modelo propone el texto corregido de cada subtítulo (ortografía, tildes, palabras mal reconocidas que no encajan,
mayúsculas). Aquí se FILTRA lo que propone: solo se aceptan cambios pequeños palabra a palabra; si reescribe la frase,
resume, quita o añade ideas, la propuesta se descarta. Nada se aplica solo: la interfaz muestra las diferencias y el
usuario acepta o rechaza cada una (después se aplican con `caption.edit_text`, que conserva los tiempos de las palabras
que no cambian).
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from collections.abc import Callable

from .provider import LLMProvider

BATCH = 20  # subtítulos por consulta
MAX_SEGMENTS = 1500
MIN_SIMILARITY = 0.6  # parecido mínimo (por palabras) entre el original y la corrección
MAX_CHANGED_SHARE = 0.4  # como mucho el 40 % de las palabras cambiadas (y al menos 2 permitidas)
MAX_LENGTH_DIFF = 2  # palabras de más o de menos

SYSTEM = (
    "Eres corrector ortográfico de subtítulos en español generados por reconocimiento de voz. Corrige TODAS las faltas "
    "de ortografía: tildes que faltan o sobran (cómo, qué, está, sé, más, papá, canción, llegó…), letras confundidas "
    "(b/v, c/s/z, g/j, h que falta o sobra, ll/y) y palabras que suenan igual pero no encajan («haber» por «a ver», "
    "«hecho» por «echo»). NO cambies nada más: deja las palabras, el orden, el estilo y la forma de hablar (muletillas, "
    "repeticiones, coloquialismos), no resumas, no añadas ni quites palabras y no añadas puntuación ni mayúsculas. Si un "
    "subtítulo no tiene faltas, devuélvelo exactamente igual. Responde con el mismo id de cada subtítulo."
)
SCHEMA = {
    "type": "object",
    "required": ["items"],
    "additionalProperties": False,
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "text"],
                "additionalProperties": False,
                "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
            },
        }
    },
}
_WORD = re.compile(r"\S+")


def word_changes(original: str, corrected: str) -> list[dict]:
    """Cambios palabra a palabra: [{from, to}] (`from` o `to` vacíos para palabras quitadas o añadidas)."""
    a, b = _WORD.findall(original), _WORD.findall(corrected)
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag != "equal":
            out.append({"from": " ".join(a[i1:i2]), "to": " ".join(b[j1:j2])})
    return out


def _plain(word: str) -> str:
    """La palabra sin mayúsculas, tildes ni signos: corregir una tilde o una mayúscula no cuenta como cambiar la palabra."""
    decomposed = unicodedata.normalize("NFKD", word.lower())
    return re.sub(r"[^\w]", "", "".join(c for c in decomposed if not unicodedata.combining(c)))


def acceptable(original: str, corrected: str) -> bool:
    """¿Es una corrección pequeña (y no una reescritura)?"""
    a, b = _WORD.findall(original), _WORD.findall(corrected)
    if not b or a == b:
        return False
    if abs(len(a) - len(b)) > MAX_LENGTH_DIFF:
        return False
    sm = difflib.SequenceMatcher(a=[_plain(w) for w in a], b=[_plain(w) for w in b], autojunk=False)
    if sm.ratio() < MIN_SIMILARITY:
        return False
    changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal")
    return changed <= max(2, int(MAX_CHANGED_SHARE * len(a)))


def proofread(
    provider: LLMProvider, segments: list[dict], progress: Callable[[float, str | None], None] = lambda _f, _m=None: None,
    check: Callable[[], None] = lambda: None,
) -> dict:  # fmt: skip
    """`segments`: [{set_id, segment_id, text}]. Devuelve {suggestions: [{set_id, segment_id, original, text, changes}],
    reviewed, rejected} (rechazadas = propuestas que reescribían demasiado)."""
    segments = segments[:MAX_SEGMENTS]
    keyed = {f"s{i}": s for i, s in enumerate(segments)}
    keys = list(keyed)
    suggestions: list[dict] = []
    rejected = 0
    for start in range(0, len(keys), BATCH):
        check()
        chunk = keys[start : start + BATCH]
        progress(start / max(1, len(keys)), f"Revisando los subtítulos {start + 1}–{start + len(chunk)} de {len(keys)}…")
        listing = "\n".join(f'{{"id": "{k}", "text": {_quote(keyed[k]["text"])}}}' for k in chunk)
        answer = provider.chat_json(SYSTEM, f"Subtítulos (en orden):\n{listing}", SCHEMA, name="correcciones",
                                    max_tokens=120 + 60 * len(chunk))  # fmt: skip
        for item in answer.get("items") or []:
            seg = keyed.get(item.get("id")) if item.get("id") in chunk else None
            if seg is None:
                continue
            fixed = " ".join(str(item.get("text") or "").split())
            original = " ".join(seg["text"].split())
            if fixed == original:
                continue
            if not acceptable(original, fixed):
                rejected += 1
                continue
            suggestions.append({
                "set_id": seg["set_id"], "segment_id": seg["segment_id"], "original": original, "text": fixed,
                "changes": word_changes(original, fixed),
            })  # fmt: skip
    progress(1.0, None)
    return {"suggestions": suggestions, "reviewed": len(keys), "rejected": rejected}


def _quote(text: str) -> str:
    import json

    return json.dumps(" ".join(text.split()), ensure_ascii=False)
