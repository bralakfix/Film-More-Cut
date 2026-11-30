"""Cuánto importa cada frase para entender el video: una puntuación sin modelo y, si hay modelo de lenguaje, otra con él."""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from vedit_ai.analysis import normalize_word

STOPWORDS = frozenset(
    "a al algo ante antes aqui asi aun bueno cada como con cual cuando de del desde donde dos e el ella ellos en entonces eso esa "
    "ese esto esta este estos estas es era fue ha han hay la las le les lo los mas me mi mis muy ni no nos o os otra otro para pero "
    "por porque pues que se si sin sobre son su sus te ti tu tus un una uno unos unas y ya yo vamos ok vale mira ves".split()
)  # fmt: skip
OPENERS = ("bueno", "entonces", "o sea", "pues", "este", "mira", "ok", "vale", "eh", "bien", "ya")
_DIGIT = re.compile(r"\d")


def heuristic_score(words: list[str]) -> float:
    """Puntuación 0–1 sin modelo: más contenido (palabras que no son de relleno), cifras y longitud suficiente → más importante;
    frases muy cortas o que empiezan con muletillas de apertura → menos."""
    if not words:
        return 0.0
    norm = [normalize_word(w) for w in words]
    content = sum(1 for n in norm if n and n not in STOPWORDS and len(n) > 2)
    ratio = content / len(norm)
    length = min(1.0, len(words) / 12)
    digits = 0.15 if any(_DIGIT.search(w) for w in words) else 0.0
    opener = -0.12 if norm[0] in OPENERS else 0.0
    return max(0.0, min(1.0, 0.55 * ratio + 0.35 * length + digits + opener))


RATE_SYSTEM = (
    "Eres un editor de video. Te doy frases numeradas de un video hablado (en español de México). Califica de 1 a 5 cuánto necesita "
    "el espectador cada frase para entender el mensaje: 5 = esencial (idea principal, dato, conclusión), 3 = útil, 1 = relleno, "
    "repetición o comentario sin contenido. Responde con UNA calificación por cada frase, en el mismo orden: "
    '{"scores": [{"i": 0, "score": 4}, {"i": 1, "score": 1}, ...]}.'
)


def rate_schema(n: int) -> dict:
    """Esquema que obliga a calificar exactamente `n` frases (sin él, el modelo a veces devuelve una lista vacía)."""
    schema = json.loads(json.dumps(RATE_SCHEMA))
    schema["properties"]["scores"].update(minItems=n, maxItems=n)
    return schema


RATE_SCHEMA = {
    "type": "object",
    "properties": {
        "scores": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"i": {"type": "integer"}, "score": {"type": "integer", "minimum": 1, "maximum": 5}},
                "required": ["i", "score"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["scores"],
    "additionalProperties": False,
}
BATCH = 12


def rate_with_llm(
    provider, texts: list[str], progress: Callable[[float, str | None], None] = lambda _f, _m=None: None
) -> list[float | None]:
    """Calificación 1–5 de cada frase con el modelo de lenguaje local (None si no respondió para esa frase)."""
    out: list[float | None] = [None] * len(texts)
    for start in range(0, len(texts), BATCH):
        chunk = texts[start : start + BATCH]
        numbered = "\n".join(f"{i}. {t}" for i, t in enumerate(chunk))
        progress(start / max(1, len(texts)), f"Valorando frases {start + 1}–{start + len(chunk)} de {len(texts)}…")
        res = provider.chat_json(
            RATE_SYSTEM, numbered, rate_schema(len(chunk)), name="calificaciones", max_tokens=40 * len(chunk) + 40
        )
        for item in res.get("scores", []):
            i = item.get("i")
            if isinstance(i, int) and 0 <= i < len(chunk) and out[start + i] is None:
                out[start + i] = float(item["score"])
    progress(1.0, None)
    return out
