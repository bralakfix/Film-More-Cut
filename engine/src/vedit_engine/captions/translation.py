"""Subtítulos traducidos (Fase 13, sin modelos nuevos): el mismo conjunto con el texto en otro idioma.

Cada subtítulo traducido ocupa exactamente el tiempo del original (de su primera a su última palabra, o su ajuste manual):
la traducción no sabe cuándo se dice cada palabra en el otro idioma, así que el tiempo se reparte entre las palabras
traducidas según su longitud. Lo que no se tradujo se deja en el idioma original (y se cuenta), nunca se inventa.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from datetime import UTC, datetime

from vedit_core.errors import VeditError

MIN_RATIO, MAX_RATIO = 0.25, 4.0  # longitud de la traducción frente al original (en caracteres): fuera, se descarta


def plausible(original: str, translated: str) -> bool:
    """¿Parece una traducción del subtítulo (no vacía ni desproporcionada)?"""
    a, b = len(" ".join(original.split())), len(" ".join(translated.split()))
    return b > 0 and MIN_RATIO <= b / max(1, a) <= MAX_RATIO


def _spread(words: list[dict], text: str, ids: Callable[[], str]) -> list[dict]:
    """Palabras del texto traducido repartidas en el tiempo del subtítulo original, según su longitud."""
    tokens = text.split()
    start, end = words[0]["start"], words[-1]["end"]
    weights = [len(t) + 1 for t in tokens]
    total = sum(weights)
    out, t = [], start
    for i, tok in enumerate(tokens):
        nxt = end if i == len(tokens) - 1 else start + (end - start) * sum(weights[: i + 1]) // total
        word = {"id": ids(), "text": tok, "start": t, "end": max(t + 1, nxt)}
        if words[0].get("speaker") is not None:
            word["speaker"] = words[0]["speaker"]
        out.append(word)
        t = word["end"]
    return out


def translated_set(cset: dict, translations: dict[str, str], language: str, ids: Callable[[], str]) -> tuple[dict, int]:
    """(conjunto traducido, subtítulos que se quedaron sin traducir). `translations`: id del subtítulo → texto."""
    if not translations:
        raise VeditError("translate.empty", "La traducción no devolvió ningún subtítulo.")
    new = copy.deepcopy(cset)
    missing = 0
    for seg in new["segments"]:
        text = " ".join((translations.get(seg["id"]) or "").split())
        original = " ".join(w["text"] for w in seg["words"])
        if not text or not plausible(original, text):
            missing += 1
            continue
        seg["words"] = _spread(seg["words"], text, ids)
    new["language"] = language
    new["created_at"] = datetime.now(UTC).isoformat()
    new["source"] = {**(cset.get("source") or {}), "translated_from": cset.get("language"), "untranslated": missing}
    return new, missing


__all__ = ["plausible", "translated_set"]
