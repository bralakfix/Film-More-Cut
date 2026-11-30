"""Tareas del modelo de lenguaje sobre la transcripción: resolver casos dudosos y resumir.

Regla de oro: el modelo NO inventa cortes. Solo opina sobre los hallazgos que ya propuso el análisis determinista
(confianza intermedia) y resume el texto. Toda su salida está restringida por un JSON Schema y se revisa igual que
el resto del plan.
"""

from __future__ import annotations

from collections.abc import Callable

from vedit_ai.analysis import Transcript

from .provider import LLMProvider

BATCH = 8
Progress = Callable[[float, str | None], None]

CLASSIFY_SYSTEM = """Eres un editor de video que revisa la transcripción de una grabación en español de México.
Cada caso propone ELIMINAR un fragmento marcado entre [[ ]]. Decide si eliminarlo mejora la fluidez SIN cambiar el \
significado ni la intención de lo dicho.
Criterios:
- «este», «esta», «esto» como demostrativo («este video», «esta parte») se conserva; como muletilla («este… bueno») se elimina.
- «o sea», «pues», «bueno» que conectan ideas con sentido se conservan; como relleno se eliminan.
- Una repetición por tartamudeo o corrección se elimina; una repetición enfática e intencional («muy muy bueno», «no, no, no») se conserva.
- Un falso arranque se elimina si la frase se reinicia y la versión final queda completa.
- Una pausa después de una pregunta o antes de una revelación puede ser intencional: ante la duda, conserva.
- Ante cualquier duda, conserva (remove=false).
`remove=true` significa ELIMINAR el fragmento marcado; `remove=false`, CONSERVARLO.
Ejemplos:
«vamos a ver [[eh,]] cómo funciona» → remove=true (vacilación sin contenido).
«dice que [[este]] video es largo» → remove=false (demostrativo con sentido).
«hoy [[vamos a ver]] hoy vamos a explicar cómo funciona» → remove=true (la frase se reinicia; se queda la versión completa).
«es [[muy]] muy importante, de verdad» → remove=false (énfasis intencional).
Responde solo con el JSON pedido. `confidence` es tu seguridad de 0 a 1. `reason` es una frase breve (máximo 15 palabras)."""

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "remove": {"type": "boolean"},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "reason": {"type": "string"},
                },
                "required": ["id", "remove", "confidence", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["decisions"],
    "additionalProperties": False,
}

KIND_LABEL = {"filler": "muletilla", "repetition": "repetición", "false_start": "falso arranque", "silence": "pausa"}


def _case(op: dict) -> str:
    p = op["params"]
    marked = p.get("text") or f"(pausa de {p.get('duration_s', 0):.1f} s)"
    return (
        f"[{op['id']}] tipo: {KIND_LABEL.get(op['category'], op['category'])} | "
        f"«{p.get('context_before', '')} [[{marked}]] {p.get('context_after', '')}»"
    )


def doubtful_ops(plan: dict, low: float, high: float = 0.85, limit: int = 60) -> list[dict]:
    """Cambios que merecen una segunda opinión: confianza intermedia, los más dudosos primero."""

    def worth_asking(o: dict) -> bool:
        # Las pausas se miden en el audio y el modelo no las oye: solo se consultan las que pueden ser expresivas.
        return o["category"] != "silence" or any("intencional" in n for n in o["params"].get("notes", []))

    mid = [o for o in plan["operations"] if low <= o["confidence"] < high and worth_asking(o)]
    mid.sort(key=lambda o: abs(o["confidence"] - 0.6))
    return mid[:limit]


def classify(provider: LLMProvider, ops: list[dict], progress: Progress = lambda _f, _m=None: None) -> dict[str, dict]:
    """Decisiones del modelo por id de cambio: {remove, confidence, reason}."""
    out: dict[str, dict] = {}
    batches = [ops[i : i + BATCH] for i in range(0, len(ops), BATCH)]
    for n, batch in enumerate(batches):
        progress(n / max(1, len(batches)), f"Consultando al modelo de lenguaje ({n + 1}/{len(batches)})…")
        res = provider.chat_json(
            CLASSIFY_SYSTEM,
            "Casos:\n" + "\n".join(_case(o) for o in batch),
            CLASSIFY_SCHEMA,
            name="decisiones",
            max_tokens=120 * len(batch) + 100,
        )
        wanted = {o["id"] for o in batch}
        for d in res.get("decisions", []):
            if d["id"] in wanted:
                out[d["id"]] = {
                    "remove": bool(d["remove"]),
                    "confidence": max(0.0, min(1.0, float(d["confidence"]))),
                    "reason": str(d["reason"]).strip()[:160],
                }
    return out


# Peso de la opinión del modelo según la categoría. Una repetición o un falso arranque tienen evidencia estructural
# medible (las palabras se repiten tal cual), así que el modelo pesa menos; en muletillas, que dependen del sentido,
# pesa más.
LLM_WEIGHT = {"filler": 0.6, "silence": 0.5, "repetition": 0.35, "false_start": 0.35}


def apply_decisions(plan: dict, decisions: dict[str, dict], review_below: float) -> int:
    """Mezcla la opinión del modelo con la confianza del detector (ver LLM_WEIGHT)."""
    changed = 0
    for op in plan["operations"]:
        d = decisions.get(op["id"])
        if d is None:
            continue
        heuristic = op["confidence"]
        w = LLM_WEIGHT.get(op["category"], 0.5)
        p_llm = d["confidence"] if d["remove"] else 1.0 - d["confidence"]
        op["confidence"] = round(max(0.0, min(0.99, (1 - w) * heuristic + w * p_llm)), 3)
        d = {**d, "weight": w}
        op["params"]["llm"] = {**d, "heuristic_confidence": heuristic}
        op["params"]["needs_review"] = op["confidence"] < review_below
        if not d["remove"] and d["confidence"] >= 0.6:
            op["params"]["notes"] = [*op["params"].get("notes", []), "El modelo de lenguaje recomienda conservarlo."]
        changed += 1
    return changed


# ---- Resumen, temas y títulos ------------------------------------------------------------------------

BLOCK_SYSTEM = (
    "Eres un editor de video. Resume el fragmento de una transcripción en español de México. "
    "Responde solo con el JSON pedido: `topic` es un título corto (máximo 6 palabras) y `summary` una o dos frases."
)
BLOCK_SCHEMA = {
    "type": "object",
    "properties": {"topic": {"type": "string"}, "summary": {"type": "string"}},
    "required": ["topic", "summary"],
    "additionalProperties": False,
}
TITLES_SYSTEM = (
    "Eres un editor de video. A partir de los resúmenes de las partes de un video en español de México, "
    "escribe un resumen general (máximo 3 frases) y tres títulos distintos y atractivos para el video "
    "(máximo 10 palabras cada uno, sin comillas ni emojis). Responde solo con el JSON pedido."
)
TITLES_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "titles": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3},
    },
    "required": ["summary", "titles"],
    "additionalProperties": False,
}


def blocks(tr: Transcript, target_chars: int = 1800) -> list[tuple[int, int]]:
    """Bloques de palabras (índices primera, última) de ~`target_chars`, cortados al final de una frase si se puede."""
    out, start, size = [], 0, 0
    for i, w in enumerate(tr.words):
        size += len(w.text) + 1
        if size >= target_chars and (w.ends_sentence or size >= target_chars * 1.4):
            out.append((start, i))
            start, size = i + 1, 0
    if start < len(tr.words):
        out.append((start, len(tr.words) - 1))
    return out


def outline(provider: LLMProvider, tr: Transcript, progress: Progress = lambda _f, _m=None: None) -> dict:
    """Resumen general, tres títulos y los temas por bloque (con su tiempo de origen)."""
    spans = blocks(tr)
    topics = []
    for n, (a, b) in enumerate(spans):
        progress(n / (len(spans) + 1), f"Resumiendo la parte {n + 1} de {len(spans)}…")
        res = provider.chat_json(BLOCK_SYSTEM, tr.text(a, b), BLOCK_SCHEMA, name="parte", max_tokens=220)
        topics.append(
            {
                "start": tr.words[a].start,
                "end": tr.words[b].end,
                "topic": res["topic"].strip(),
                "summary": res["summary"].strip(),
                "first_word": a,
                "last_word": b,
            }
        )
    progress(len(spans) / (len(spans) + 1), "Escribiendo resumen y títulos…")
    joined = "\n".join(f"Parte {i + 1}: {t['summary']}" for i, t in enumerate(topics))
    res = provider.chat_json(TITLES_SYSTEM, joined, TITLES_SCHEMA, name="titulos", max_tokens=320)
    return {
        "summary": res["summary"].strip(),
        "titles": [t.strip() for t in res["titles"]],
        "topics": topics,
    }
