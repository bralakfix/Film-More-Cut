"""Traducción de subtítulos con el modelo de lenguaje local (Fase 13, sin modelos nuevos: Qwen3-8B ya instalado).

El modelo traduce cada subtítulo por separado (con los de alrededor como contexto en el mismo lote) y responde en JSON con
el mismo id. Una respuesta vacía o desproporcionada se descarta y ese subtítulo se queda en el idioma original: el
resultado dice cuántos. Nada se aplica solo: la interfaz deja exportarlos o usarlos en el montaje.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from vedit_engine.captions.translation import plausible

from .provider import LLMProvider

BATCH = 15  # subtítulos por consulta
MAX_SEGMENTS = 1500
LANGUAGES = {"en": "inglés", "es": "español", "fr": "francés", "pt": "portugués", "it": "italiano", "de": "alemán"}

SYSTEM = (
    "Eres traductor profesional de subtítulos. Traduce cada subtítulo al {lang}: natural, fiel al sentido y tan breve como "
    "el original, para que se pueda leer en el mismo tiempo. Usa los subtítulos de alrededor como contexto, pero traduce "
    "cada uno por separado, sin mover frases de uno a otro. Conserva los nombres propios, no añadas explicaciones ni notas "
    "y no dejes nada sin traducir. Responde con el mismo id de cada subtítulo."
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


def translate(
    provider: LLMProvider, segments: list[dict], target: str,
    progress: Callable[[float, str | None], None] = lambda _f, _m=None: None, check: Callable[[], None] = lambda: None,
) -> dict:  # fmt: skip
    """`segments`: [{segment_id, text}] en orden. Devuelve {translations: {segment_id: texto}, reviewed, discarded}."""
    if target not in LANGUAGES:
        raise ValueError(f"Idioma no admitido: {target}")
    segments = segments[:MAX_SEGMENTS]
    keyed = {f"s{i}": s for i, s in enumerate(segments)}
    keys = list(keyed)
    system = SYSTEM.format(lang=LANGUAGES[target])
    translations: dict[str, str] = {}
    discarded = 0
    for start in range(0, len(keys), BATCH):
        check()
        chunk = keys[start : start + BATCH]
        progress(start / max(1, len(keys)), f"Traduciendo los subtítulos {start + 1}–{start + len(chunk)} de {len(keys)}…")
        listing = "\n".join(
            f'{{"id": "{k}", "text": {json.dumps(" ".join(keyed[k]["text"].split()), ensure_ascii=False)}}}' for k in chunk
        )
        answer = provider.chat_json(system, f"Subtítulos (en orden):\n{listing}", SCHEMA, name="traduccion",
                                    max_tokens=160 + 80 * len(chunk))  # fmt: skip
        for item in answer.get("items") or []:
            if item.get("id") not in chunk:
                continue
            seg = keyed[item["id"]]
            text = " ".join(str(item.get("text") or "").split())
            if not plausible(seg["text"], text):
                discarded += 1
                continue
            translations[seg["segment_id"]] = text
    progress(1.0, None)
    return {"translations": translations, "reviewed": len(keys), "discarded": discarded}
