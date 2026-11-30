"""Proyección de los subtítulos (tiempo de ORIGEN) sobre el montaje (tiempo de la LÍNEA DE TIEMPO).

Es lo que mantiene los subtítulos sincronizados después de cortar, mover o recortar: cada palabra se coloca donde
suena dentro de cada clip que usa su medio. Una palabra que cae fuera de todos los clips desaparece; una que queda
partida por un borde de clip se descarta y se cuenta como «palabra cortada» para que el validador la señale.
"""

from __future__ import annotations

from fractions import Fraction

from ..timeline.model import clip_end, source_span, speed_of
from .model import segment_end, segment_start


def _clips_for_media(doc: dict, media_ids: set[str]) -> dict[str, list[tuple[dict, dict]]]:
    out: dict[str, list[tuple[dict, dict]]] = {m: [] for m in media_ids}
    for track in doc["timeline"]["tracks"]:
        if track.get("hidden"):
            continue
        for clip in track["clips"]:
            if clip.get("media_id") in out:
                out[clip["media_id"]].append((track, clip))
    for lst in out.values():
        lst.sort(key=lambda tc: tc[1]["timeline_start"])
    return out


def cue_to_source_at(clip_start: int, src_in: int, speed: Fraction, t: int) -> int:
    """Instante del origen que suena en el instante `t` del montaje dentro de un clip con esa velocidad."""
    return src_in + int((t - clip_start) * speed)


def cue_to_source(cue: dict, t: int) -> int:
    """Convierte un instante del montaje a tiempo de origen para un subtítulo (con la velocidad de su clip)."""
    s = cue["speed"]
    return cue_to_source_at(cue["clip_start"], cue["source_in"], Fraction(s["num"], s["den"]), t)


def _cue_for(cset: dict, seg: dict, clip: dict) -> dict | None:
    """Subtítulo de un segmento dentro de un clip, o None si ninguna palabra queda dentro."""
    src_in = clip.get("source_in", 0)
    src_out = src_in + source_span(clip)
    speed = speed_of(clip)
    start0 = clip["timeline_start"]
    offset = start0 - src_in  # con velocidad 1: tiempo de montaje = tiempo de origen + offset

    def to_tl(src: int) -> int:
        """Instante del montaje donde suena el instante `src` del origen (con la velocidad del clip)."""
        return start0 + int(Fraction(src - src_in) / speed) if speed != 1 else src + offset

    visible, cut = [], 0
    ramp = clip.get("ramp")  # escalón de una rampa de velocidad: los bordes entre escalones no parten palabras
    for w in seg["words"]:
        if w["end"] <= src_in or w["start"] >= src_out:
            continue  # fuera del clip
        if w["start"] < src_in or w["end"] > src_out:
            if ramp and w["start"] >= src_in and ramp["index"] < ramp["of"] - 1:
                pass  # empieza aquí y sigue en el escalón siguiente: se muestra en éste
            elif ramp and w["start"] < src_in and ramp["index"] > 0:
                continue  # empezó en el escalón anterior: ya se mostró allí
            else:
                cut += 1  # partida por un borde del clip
                continue
        visible.append({**w, "start": to_tl(w["start"]), "end": to_tl(w["end"])})
    if not visible:
        return None
    start, end = visible[0]["start"], visible[-1]["end"]
    # Ajuste manual de entrada/salida (tiempo de origen) si cae dentro del clip.
    s_over, e_over = seg.get("start"), seg.get("end")
    if s_over is not None and src_in <= s_over < src_out:
        start = to_tl(s_over)
    if e_over is not None and src_in < e_over <= src_out:
        end = to_tl(e_over)
    if end <= start:
        end = visible[-1]["end"]
    speaker = dominant_speaker(visible)
    return {
        "id": f"{seg['id']}@{clip['id']}",
        "set_id": cset["id"],
        "segment_id": seg["id"],
        "clip_id": clip["id"],
        "media_id": cset["media_id"],
        "start": start,
        "end": end,
        "offset": offset,
        "clip_start": start0,
        "source_in": src_in,
        "speed": {"num": speed.numerator, "den": speed.denominator},
        "source_start": cue_to_source_at(start0, src_in, speed, start),
        "source_end": cue_to_source_at(start0, src_in, speed, end),
        "words": visible,
        "text": " ".join(w["text"] for w in visible),
        "uncertain": any(w.get("uncertain") for w in visible),
        "cut_words": cut,
        "partial": len(visible) < len(seg["words"]),
        "speaker": speaker,
        "speaker_color": speaker_color(cset, speaker),
    }


def dominant_speaker(words: list[dict]) -> str | None:
    """El hablante con más palabras del subtítulo (el primero que aparece, si empatan), o None si no hay etiquetas."""
    counts: dict[str, int] = {}
    for w in words:
        if w.get("speaker"):
            counts[w["speaker"]] = counts.get(w["speaker"], 0) + 1
    return max(counts, key=lambda s: counts[s]) if counts else None


def speaker_color(cset: dict, speaker: str | None) -> str | None:
    if not speaker:
        return None
    key = speaker.strip().lower()
    return next((s["color"].upper() for s in cset.get("speakers") or [] if s["name"].strip().lower() == key), None)


def project_cues(doc: dict) -> list[dict]:
    """Todos los subtítulos visibles en el montaje, ordenados por tiempo."""
    sets = doc.get("captions") or []
    if not sets:
        return []
    clips = _clips_for_media(doc, {s["media_id"] for s in sets})
    cues: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for cset in sets:
        for _track, clip in clips.get(cset["media_id"], []):
            if speed_of(clip) == 0:
                continue  # fotograma congelado: no hay voz que subtitular
            for seg in cset["segments"]:
                # Atajo: un segmento completamente fuera del rango de origen del clip no se proyecta.
                if segment_end(seg) <= clip.get("source_in", 0) or segment_start(seg) >= clip.get(
                    "source_in", 0
                ) + source_span(clip):
                    continue
                cue = _cue_for(cset, seg, clip)
                if cue is None:
                    continue
                key = (seg["id"], cue["start"])
                if key in seen:  # el mismo contenido en dos pistas a la vez no se duplica
                    continue
                seen.add(key)
                cues.append(cue)
    return sorted(cues, key=lambda c: (c["start"], c["end"]))


def find_cue(doc: dict, cue_id: str) -> dict | None:
    return next((c for c in project_cues(doc) if c["id"] == cue_id), None)


def timeline_to_source_for(cue: dict, timeline_time: int) -> int:
    """Convierte un instante del montaje a tiempo de origen para un subtítulo."""
    return cue_to_source(cue, timeline_time)


__all__ = ["clip_end", "cue_to_source", "find_cue", "project_cues", "timeline_to_source_for"]
