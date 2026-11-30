"""Intérprete con el modelo de lenguaje local: para los comentarios que las reglas no reconocen con seguridad.

La salida está restringida por un JSON Schema a campos planos (intención del catálogo + parámetros acotados). El modelo no
escribe operaciones ni elige clips: solo dice QUÉ pide el comentario; el planificador lo traduce y lo valida.
"""

from __future__ import annotations

from .intents import COLOR_ADJUSTS, GRAPHICS, INTENTS, POSITION_XY, STICKERS, TARGETS, TRANSITIONS, Interpretation

SYSTEM = """Eres un editor de video que traduce comentarios de revisión (en español de México) a UNA acción concreta.
Recibes el comentario, el tipo que marcó el usuario, el texto que se dice alrededor de ese momento y, si existen, el tono del
perfil de edición y reglas de estilo del usuario. Elige la intención que mejor describa lo que pide:
- remove_phrase: quitar una frase (scope=sentence) o unos segundos (scope=seconds, con seconds y direction before/after/around).
- shorten_pause: acortar una pausa o un silencio largo.
- volume: subir o bajar el volumen (target voice, music, clip o any; delta_db en dB, positivo sube y negativo baja).
- denoise: reducir ruido de fondo. color: ajustar color (adjust). caption_text: corregir el texto de un subtítulo (text).
- caption_speaker: el subtítulo tiene mal puesto quién habla (mal etiquetado); en `speaker` el nombre de quien habla de
  verdad, escrito como en la lista de hablantes si se parece a uno. No es caption_text: el texto no cambia.
- add_graphic: añadir un rótulo, título, tarjeta o resaltado (template, text, seconds). Si pide un sticker o una flecha,
  pon en `sticker` cuál de la lista (si no dice cuál, intent none y pregunta) y en `position` dónde, si lo dice. No hay
  banco de imágenes: si pide una imagen o foto que no está adjunta, intent none y pide que la adjunte.
- speed: cambiar velocidad (factor).
- zoom: acercar la imagen (amount). fade: fundido (edge in/out, seconds). split: dividir el clip. transition: transición.
- none: si el comentario no pide ningún cambio concreto o falta información; en `question` escribe qué necesitas saber.
Ejemplos: «se puso a Ana pero es Luis» → caption_speaker, speaker=Luis; «aquí dice mal, es "hola a todos"» → caption_text;
«baja un poco la música» → volume, target=music, delta_db=-4; «quita esta frase» → remove_phrase, scope=sentence.
Reglas: no inventes datos que el comentario no da. Si dudas entre dos intenciones, elige none y haz la pregunta.
`confidence` es tu seguridad de 0 a 1; `rationale` es una frase breve. Rellena los campos que no apliquen con su valor neutro."""

SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"enum": list(INTENTS)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "rationale": {"type": "string"},
        "question": {"type": "string"},
        "scope": {"enum": ["sentence", "seconds"]},
        "seconds": {"type": "number", "minimum": 0, "maximum": 60},
        "direction": {"enum": ["before", "after", "around"]},
        "target": {"enum": list(TARGETS)},
        "delta_db": {"type": "number", "minimum": -30, "maximum": 30},
        "adjust": {"enum": [*COLOR_ADJUSTS, "none"]},
        "text": {"type": "string"},
        "speaker": {"type": "string"},
        "template": {"enum": list(GRAPHICS)},
        "factor": {"type": "number", "minimum": 0.25, "maximum": 4},
        "amount": {"type": "number", "minimum": 1, "maximum": 4},
        "edge": {"enum": ["in", "out"]},
        "kind": {"enum": list(TRANSITIONS)},
        "sticker": {"enum": [*STICKERS, "none"]},
        "position": {"enum": [*POSITION_XY, "none"]},
    },
    "required": [
        "intent", "confidence", "rationale", "question", "scope", "seconds", "direction", "target", "delta_db", "adjust",
        "text", "speaker", "template", "factor", "amount", "edge", "kind", "sticker", "position",
    ],
    "additionalProperties": False,
}  # fmt: skip


def _params(intent: str, r: dict) -> dict:
    if intent == "remove_phrase":
        return {"scope": r["scope"], "seconds": r["seconds"] or 2.0, "direction": r["direction"]}
    if intent == "volume":
        return {"target": r["target"], "delta_db": r["delta_db"] or 4.0}
    if intent == "color":
        return {"adjust": r["adjust"]}
    if intent in ("caption_text",):
        return {"text": r["text"].strip()}
    if intent == "caption_speaker":
        return {"speaker": r["speaker"].strip()[:40]}
    if intent == "add_graphic":
        position = r.get("position") if r.get("position") in POSITION_XY else None
        if r.get("sticker") in STICKERS:  # etapa 11: un sticker incluido, no un rótulo de texto
            return {"kind": "sticker", "template": STICKERS[r["sticker"]]["template"], "position": position,
                    "seconds": r["seconds"] or None}  # fmt: skip
        return {"template": r["template"], "text": r["text"].strip(), "seconds": r["seconds"] or 4.0}
    if intent == "speed":
        return {"factor": r["factor"]}
    if intent == "zoom":
        return {"amount": r["amount"]}
    if intent == "fade":
        return {"edge": r["edge"], "seconds": r["seconds"] or 1.0}
    if intent == "transition":
        return {"kind": r["kind"], "seconds": r["seconds"] or 0.5}
    return {}


def interpret(
    provider,
    text: str,
    type_hint: str,
    context: str,
    *,
    tone: str = "",
    instructions: list[str] | None = None,
    speakers: str = "",
) -> Interpretation:
    """Pide al modelo la intención del comentario. Devuelve una Interpretación (con `question` si faltan datos)."""
    extra = ""
    if speakers:
        extra += f"\nQuién habla en ese subtítulo: {speakers}"
    if tone:
        extra += f"\nTono del perfil de edición: {tone}"
    if instructions:
        extra += "\nReglas de estilo del usuario:\n" + "\n".join(f"- {i}" for i in instructions[:8])
    user = f"Comentario: «{text}»\nTipo marcado: {type_hint}\nLo que se dice alrededor: «{context or '(sin transcripción)'}»{extra}"
    res = provider.chat_json(SYSTEM, user, SCHEMA, name="comentario", max_tokens=300)
    intent = res["intent"] if res["intent"] in INTENTS else "none"
    interp = Interpretation(
        intent, max(0.0, min(1.0, float(res["confidence"]))), "llm", str(res["rationale"]).strip()[:240],
        str(res["question"]).strip()[:240], _params(intent, res),
    )  # fmt: skip
    if intent == "color" and interp.params["adjust"] == "none":
        interp.intent, interp.params = "none", {}
        interp.question = interp.question or "¿Qué ajuste de color quieres?"
    return interp
