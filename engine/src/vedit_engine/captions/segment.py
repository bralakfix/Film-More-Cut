"""Segmentación del texto en subtítulos legibles y conversión de una transcripción en un conjunto de subtítulos."""

from __future__ import annotations

from datetime import UTC, datetime

from vedit_core import timebase as tb

from .model import (
    HALLUCINATIONS,
    HIGH_COMPRESSION,
    HIGH_NO_SPEECH,
    LOW_LOGPROB,
    UNCERTAIN_PROBABILITY,
    F,
    IdFactory,
    SegmentRules,
    ends_sentence,
    ends_soft,
)

MIN_WORD_FLICKS = F // 50  # 20 ms: una palabra nunca dura cero


def _chars(words: list[dict]) -> int:
    return sum(len(w["text"]) for w in words) + max(0, len(words) - 1)


def _best_break(buf: list[dict]) -> int:
    """Posición (nº de palabras que se quedan) donde cortar un buffer demasiado largo: tras la última puntuación
    de la segunda mitad; si no hay, al final."""
    for i in range(len(buf) - 1, len(buf) // 2 - 1, -1):
        if i >= 0 and (ends_sentence(buf[i]["text"]) or ends_soft(buf[i]["text"])) and i + 1 < len(buf):
            return i + 1
    return len(buf)


def group_words(words: list[dict], rules: SegmentRules) -> list[list[dict]]:
    """Agrupa palabras en subtítulos: corta en fin de frase, en pausas largas y cuando el texto o la duración
    superan los límites (prefiriendo cortar tras una coma). Después junta los trozos demasiado cortos."""
    max_total = rules.max_total_chars
    max_dur = int(rules.max_duration_s * F)
    pause = int(rules.pause_split_s * F)
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for i, w in enumerate(words):
        if cur and (_chars([*cur, w]) > max_total or w["end"] - cur[0]["start"] > max_dur):
            k = _best_break(cur)
            groups.append(cur[:k])
            cur = cur[k:]
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        if nxt is None or (ends_sentence(w["text"]) and len(cur) >= 2) or nxt["start"] - w["end"] >= pause:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)

    # Unir fragmentos muy cortos con el vecino si caben y no hay una pausa entre ambos.
    min_dur = int(rules.min_duration_s * F)
    merged: list[list[dict]] = []
    for g in groups:
        prev = merged[-1] if merged else None
        short = g[-1]["end"] - g[0]["start"] < min_dur and _chars(g) <= 14
        if (
            prev
            and short
            and not ends_sentence(prev[-1]["text"])
            and g[0]["start"] - prev[-1]["end"] < pause
            and _chars([*prev, *g]) <= max_total
            and g[-1]["end"] - prev[0]["start"] <= max_dur
        ):
            prev.extend(g)
        else:
            merged.append(list(g))
    return merged


def make_segments(words: list[dict], rules: SegmentRules, ids: IdFactory) -> list[dict]:
    return [{"id": ids(), "words": g} for g in group_words(words, rules)]


def _is_hallucination(text: str, seg: dict) -> bool:
    low = text.lower()
    if not any(h in low for h in HALLUCINATIONS):
        return False
    return seg.get("avg_logprob", 0) < -0.5 or seg.get("no_speech_prob", 0) > 0.3


def words_from_transcript(result: dict, ids: IdFactory) -> tuple[list[dict], list[dict]]:
    """Palabras (en flicks) de una transcripción del trabajador, con las dudosas marcadas.

    Devuelve (palabras, segmentos_descartados). Nunca se inventa texto: lo que el modelo no oyó con seguridad se marca
    para revisión, y solo se descarta lo que es a la vez una frase típicamente alucinada y de baja confianza.
    """
    words: list[dict] = []
    dropped: list[dict] = []
    last_end = 0
    for seg in result["segments"]:
        text = seg.get("text", "").strip()
        if not seg.get("words") or not text:
            continue
        if _is_hallucination(text, seg):
            dropped.append({"text": text, "reason": "Frase típicamente inventada sobre silencio o música."})
            continue
        seg_doubtful = (
            seg.get("avg_logprob", 0) < LOW_LOGPROB
            or seg.get("no_speech_prob", 0) > HIGH_NO_SPEECH
            or seg.get("compression_ratio", 0) > HIGH_COMPRESSION  # texto muy repetitivo: bucle del modelo
        )
        for w in seg["words"]:
            start = max(tb.seconds_to_flicks(w["start"]), last_end)  # tiempos monótonos
            end = max(tb.seconds_to_flicks(w["end"]), start + MIN_WORD_FLICKS)
            prob = float(w.get("probability", 1.0))
            word = {"id": ids(), "text": w["text"], "start": start, "end": end, "probability": round(prob, 3)}
            if prob < UNCERTAIN_PROBABILITY or seg_doubtful:
                word["uncertain"] = True
            words.append(word)
            last_end = end
    return words, dropped


def build_set(
    result: dict,
    media_id: str,
    ids: IdFactory,
    rules: SegmentRules | None = None,
    *,
    auto_adjust: bool = True,
    source_extra: dict | None = None,
) -> dict:
    """Conjunto de subtítulos a partir de una transcripción. Con `auto_adjust` False se respetan los segmentos de Whisper."""
    words, dropped = words_from_transcript(result, ids)
    rules = rules or SegmentRules()
    if auto_adjust:
        segments = make_segments(words, rules, ids)
    else:
        by_text, segments = iter(words), []
        for seg in result["segments"]:
            n = len([w for w in seg.get("words", []) if w["text"].strip()])
            chunk = [w for _, w in zip(range(n), by_text, strict=False)]
            if chunk:
                segments.append({"id": ids(), "words": chunk})
    engine = result.get("engine", {})
    return {
        "id": ids(),
        "media_id": media_id,
        "language": result.get("language"),
        "created_at": datetime.now(UTC).isoformat(),
        "source": {
            "engine": engine.get("name"),
            "device": engine.get("device"),
            "compute_type": engine.get("compute_type"),
            "language_probability": result.get("language_probability"),
            "stats": result.get("stats"),
            "auto_adjust": auto_adjust,
            "dropped_segments": dropped,
            **(source_extra or {}),
        },
        "segments": segments,
    }
