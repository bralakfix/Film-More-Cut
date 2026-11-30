"""Edición por transcripción (Fase 10, punto 7): borrar palabras del texto corta ese tramo del montaje.

Las palabras son las de los subtítulos proyectados sobre el montaje (`project_cues`), con tiempos del montaje. Las elegidas
que van seguidas forman un tramo: desde el inicio de la primera hasta el comienzo de la palabra siguiente, para que no
quede la pausa que había entre ellas, pero sin pasar de `MAX_PAUSE` tras la última borrada (un silencio largo o un tramo
de música detrás no se lleva entero). El corte lo hace `timeline.remove_ranges`: en todas las pistas a la vez (la imagen
y el sonido no se desfasan), cerrando huecos y en un solo paso que se deshace.
"""

from __future__ import annotations

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

MAX_PAUSE = tb.FLICKS_PER_SECOND // 2  # de la pausa tras lo borrado se quita como mucho medio segundo


def word_cut_ranges(cues: list[dict], picks: list[tuple[str, str]]) -> list[tuple[int, int]]:
    """Tramos del montaje [inicio, fin) que hay que quitar para borrar las palabras `picks` ((cue_id, word_id)).

    Las palabras se recorren en el orden del montaje; las elegidas seguidas, aunque estén en subtítulos distintos, dan un
    solo tramo. Error si alguna palabra no está en el montaje (el texto cambió desde que se eligió)."""
    flat = sorted(((c["id"], w) for c in cues for w in c["words"]), key=lambda x: (x[1]["start"], x[1]["end"]))
    keys = [(cid, w["id"]) for cid, w in flat]
    wanted = set(picks)
    if not wanted:
        raise VeditError("transcript.nothing_selected", "Elige al menos una palabra para cortar.")
    if wanted - set(keys):
        raise VeditError(
            "transcript.unknown_word", "Algunas palabras elegidas ya no están en el montaje: vuelve a elegirlas."
        )
    ranges: list[tuple[int, int]] = []
    i = 0
    while i < len(flat):
        if keys[i] not in wanted:
            i += 1
            continue
        j = i
        while j + 1 < len(flat) and keys[j + 1] in wanted:
            j += 1
        start, last_end = flat[i][1]["start"], flat[j][1]["end"]
        end = last_end
        if j + 1 < len(flat):  # hasta la palabra siguiente, sin llevarse una pausa larga
            end = max(last_end, min(flat[j + 1][1]["start"], last_end + MAX_PAUSE))
        if ranges and start <= ranges[-1][1]:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
        else:
            ranges.append((start, end))
        i = j + 1
    return ranges


def cut_label(cues: list[dict], picks: list[tuple[str, str]], limit: int = 40) -> str:
    """Nombre del paso en el historial: «Cortar texto: «primeras palabras…»»."""
    wanted = set(picks)
    words = [w["text"] for c in cues for w in c["words"] if (c["id"], w["id"]) in wanted]
    text = " ".join(words)
    return f"Cortar texto: «{text[:limit].rstrip()}{'…' if len(text) > limit else ''}»"


__all__ = ["MAX_PAUSE", "cut_label", "word_cut_ranges"]
