"""De una interpretación a una propuesta concreta: operaciones de la línea de tiempo validadas, resumen y avisos.

El planificador NO escribe nada. Elige los clips y los tiempos con reglas deterministas (la frase bajo el cabezal, la pausa más
cercana, el clip de la pista adecuada…), calcula el documento resultante aplicando las operaciones sobre una copia y marca la
propuesta como destructiva, ambigua o que afecta a varias pistas. Esas marcas deciden si hace falta confirmación.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.captions import project_cues
from vedit_engine.captions.ops import speaker_names
from vedit_engine.timeline import Grid, apply_steps, clip_end, edit_step, timeline_end
from vedit_engine.timeline.mapping import clips_at

from .intents import (
    COLOR_STEPS,
    GRAPHICS,
    POSITION_LABELS,
    POSITION_XY,
    STICKER_BY_TEMPLATE,
    STICKERS,
    TRANSITIONS,
    Interpretation,
)

F = tb.FLICKS_PER_SECOND
CONFIDENCE_FLOOR = 0.6  # por debajo, la propuesta se considera ambigua
DEFAULT_CONFIRM_OVER_S = 2.0
KEEP_PAUSE_S = 0.3
AUDIO_TRACKS = ("voice", "video", "audio")


def _fold(text: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in text if c.isalnum() and unicodedata.category(c) != "Mn")


def match_speaker(wanted: str, known: list[str]) -> str | None:
    """El hablante conocido al que se refiere `wanted`: igual (sin mayúsculas ni acentos), uno empieza como el otro
    («Leo» y «Leonardo») o muy parecido. Ninguno si no hay uno claro."""
    import difflib

    w = _fold(wanted)
    if not w:
        return None
    folded = {k: _fold(k) for k in known}
    for k, f in folded.items():
        if f == w:
            return k
    prefix = [k for k, f in folded.items() if min(len(f), len(w)) >= 3 and (f.startswith(w) or w.startswith(f))]
    if len(prefix) == 1:
        return prefix[0]
    close = difflib.get_close_matches(w, list(folded.values()), n=2, cutoff=0.75)
    if len(close) == 1:
        return next(k for k, f in folded.items() if f == close[0])
    return None


class Unmappable(Exception):
    """La intención se entendió, pero no se puede aplicar aquí (con el motivo para el usuario)."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _secs(flicks: int) -> float:
    return flicks / F


def _flicks(seconds: float) -> int:
    return round(seconds * F)


class Planner:
    def __init__(
        self, doc: dict, *, keep_pause_s: float = KEEP_PAUSE_S, confirm_over_s: float = DEFAULT_CONFIRM_OVER_S,
        graphic_params: Callable[[str, dict], dict] | None = None,
    ):  # fmt: skip
        self.doc = doc
        self.grid = Grid.of(doc)
        self.cues = project_cues(doc)
        self.keep_pause_s = keep_pause_s
        self.confirm_over_s = confirm_over_s
        self.graphic_params = graphic_params or (lambda _template, params: params)
        self.ambiguous: list[str] = []
        self.removed_ranges: list[tuple[int, int]] = []
        self.span_end: int | None = None  # fin del tramo que señala el comentario (si es un tramo)

    # ---- Selección de lo que señala el comentario -------------------------------------------------
    def clips(self, t: int, kinds: tuple[str, ...], need_media: bool = True) -> list[tuple[dict, dict]]:
        out = []
        for track, clip in clips_at(self.doc, t):
            if track["kind"] not in kinds or track.get("locked"):
                continue
            if need_media and not clip.get("media_id"):
                continue
            out.append((track, clip))
        return out

    def one_clip(self, t: int, kinds: tuple[str, ...], what: str) -> tuple[dict, dict]:
        found = self.clips(t, kinds)
        if not found:
            raise Unmappable(f"No hay {what} en este punto de la línea de tiempo.")
        if len(found) > 1:
            self.ambiguous.append(f"Hay {len(found)} clips de {what} en este punto: se usará el de la fila superior.")
        return found[0]

    def media_clips(self, t: int) -> list[tuple[dict, dict]]:
        return [(tr, c) for tr, c in clips_at(self.doc, t) if c.get("media_id") and not tr.get("locked")]

    def cue_at(self, t: int, tolerance_s: float = 1.0) -> dict | None:
        inside = [c for c in self.cues if c["start"] <= t < c["end"]]
        if inside:
            return inside[0]
        near = [
            c
            for c in self.cues
            if abs(c["start"] - t) <= _flicks(tolerance_s) or abs(c["end"] - t) <= _flicks(tolerance_s)
        ]
        return min(near, key=lambda c: min(abs(c["start"] - t), abs(c["end"] - t))) if near else None

    def gap_near(self, t: int, reach_s: float = 1.5) -> tuple[int, int] | None:
        """Hueco entre palabras (en la línea de tiempo) que contiene `t` o el más largo a menos de `reach_s` de él."""
        words = sorted((w["start"], w["end"]) for c in self.cues for w in c["words"])
        gaps = [
            (a_end, b_start)
            for (_a, a_end), (b_start, _b) in zip(words, words[1:], strict=False)
            if b_start - a_end >= _flicks(0.35)
        ]
        containing = [g for g in gaps if g[0] <= t <= g[1]]
        if containing:
            return containing[0]
        near = [g for g in gaps if g[0] - _flicks(reach_s) <= t <= g[1] + _flicks(reach_s)]
        return max(near, key=lambda g: g[1] - g[0]) if near else None

    # ---- Intenciones → operaciones ---------------------------------------------------------------
    def plan(self, interp: Interpretation, t: int) -> tuple[list[dict], list[str]]:
        method = getattr(self, f"_do_{interp.intent}")
        return method(interp.params, t)

    def _remove(self, lo: int, hi: int, label: str) -> tuple[list[dict], list[str]]:
        lo, hi = max(0, self.grid.snap(lo)), min(timeline_end(self.doc), self.grid.snap(hi))
        if hi - lo < self.grid.frame:
            raise Unmappable("El tramo a quitar es demasiado corto.")
        self.removed_ranges.append((lo, hi))
        return (
            [{"op": "timeline.remove_ranges", "ranges": [{"start": lo, "end": hi}], "ripple": True, "label": label}],
            [f"{label}: de {_secs(lo):.2f} s a {_secs(hi):.2f} s ({_secs(hi - lo):.2f} s)."],
        )

    def _do_remove_phrase(self, p: dict, t: int):
        if p.get("scope") == "seconds":
            s = _flicks(float(p.get("seconds") or 2))
            direction = p.get("direction", "around")
            lo, hi = (
                (t - s, t)
                if direction == "before"
                else (t, t + s)
                if direction == "after"
                else (t - s // 2, t + s // 2)
            )
            return self._remove(lo, hi, f"Quitar {_secs(s):g} s")
        cue = self.cue_at(t)
        if cue is None:
            raise Unmappable(
                "No hay subtítulos en este punto para saber dónde empieza y acaba la frase. Indica los segundos a quitar."
            )
        return self._remove(cue["start"], cue["end"], "Quitar la frase")

    def _do_shorten_pause(self, p: dict, t: int):
        gap = self.gap_near(t)
        if gap is None:
            raise Unmappable("No encuentro una pausa cerca de este punto (hace falta la transcripción).")
        keep = _flicks(float(p.get("keep_s") or self.keep_pause_s))
        if gap[1] - gap[0] <= keep + _flicks(0.1):
            raise Unmappable("Esa pausa ya es corta.")
        half = keep // 2
        return self._remove(gap[0] + half, gap[1] - half, "Acortar la pausa")

    def _volume_clips(self, target: str, t: int) -> list[tuple[dict, dict]]:
        kinds = {
            "voice": ("voice", "video", "audio"),
            "music": ("music",),
            "clip": ("video", "audio", "voice", "music"),
            "any": AUDIO_TRACKS + ("music",),
        }[target]
        found = [
            (tr, c) for tr, c in self.clips(t, kinds)
            if (m := next((m for m in self.doc["media"] if m["id"] == c["media_id"]), None)) and m["kind"] != "image" and (m.get("probe") or {}).get("audio")
        ]  # fmt: skip
        if not found:
            raise Unmappable("No hay audio de ese tipo en este punto.")
        if target in ("any", "clip") and len({tr["id"] for tr, _ in found}) > 1:
            self.ambiguous.append("Hay audio en varias pistas en este punto: se cambia solo el de la pista superior.")
            found = found[:1]
        return found

    def _do_volume(self, p: dict, t: int):
        found = self._volume_clips(p.get("target", "any"), t)
        delta = float(p.get("delta_db", 0))
        if span := self._span(t):  # etapa 12: solo durante el tramo del comentario (también su audio vinculado)
            _tr, clip = found[0]
            current = (clip.get("params") or {}).get("volume_db", 0)
            new = max(-60.0, min(24.0, current + delta))
            end = min(span[1], clip_end(clip))
            return (
                [{"op": "clip.range_effect", "clip_id": clip["id"], "start": t, "end": end, "kind": "volume", "value": new}],
                [f"Volumen solo en el tramo de {_secs(t):.2f} s a {_secs(end):.2f} s: {current:+g} → {new:+g} dB."],
            )  # fmt: skip
        edits, lines = [], []
        for _tr, clip in found:
            current = (clip.get("params") or {}).get("volume_db", 0)
            new = max(-60.0, min(24.0, current + delta))
            if new == current:
                continue
            edits.append({"op": "clip.update", "clip_id": clip["id"], "params": {"volume_db": new}})
            lines.append(f"Volumen del clip: {current:+g} → {new:+g} dB.")
        if not edits:
            raise Unmappable("El volumen ya está en su límite.")
        return edits, lines

    def _do_denoise(self, p: dict, t: int):
        found = self._volume_clips("voice", t)
        amount = float(p.get("amount_db", 12))
        return (
            [{"op": "clip.update", "clip_id": c["id"], "params": {"denoise_db": amount}} for _tr, c in found[:1]],
            [f"Reducción de ruido de {amount:g} dB en el clip (se mide su ruido de fondo al exportar)."],
        )

    def _span(self, t: int) -> tuple[int, int] | None:
        """Tramo del comentario (etapa 12): si señala un tramo, el cambio va solo a ese tramo con `clip.range_effect`."""
        return (t, self.span_end) if self.span_end and self.span_end > t else None

    def _do_color(self, p: dict, t: int):
        _tr, clip = self.one_clip(t, ("video",), "video")
        key, step = COLOR_STEPS[p["adjust"]]
        if span := self._span(t):
            end = min(span[1], clip_end(clip))
            return (
                [{"op": "clip.range_effect", "clip_id": clip["id"], "start": t, "end": end, "kind": "color", "value": {key: step}}],
                [f"Color solo en el tramo de {_secs(t):.2f} s a {_secs(end):.2f} s: {key} {step:+g}."],
            )  # fmt: skip
        color = dict((clip.get("params") or {}).get("color") or {})
        old = color.get(key, 0)
        limit = 3.0 if key == "exposure" else 100.0
        color[key] = round(max(-limit, min(limit, old + step)), 2)
        return (
            [{"op": "clip.update", "clip_id": clip["id"], "params": {"color": color}}],
            [f"Color del clip: {key} {old:+g} → {color[key]:+g}."],
        )

    def _do_caption_text(self, p: dict, t: int):
        cue = self.cue_at(t)
        if cue is None:
            raise Unmappable("No hay un subtítulo en este punto.")
        text = (p.get("text") or "").strip()
        if not text:
            raise Unmappable("No se indicó el texto nuevo del subtítulo.")
        return (
            [{"op": "caption.edit_text", "set_id": cue["set_id"], "segment_id": cue["segment_id"], "text": text}],
            [f"Subtítulo: «{cue['text']}» → «{text}»."],
        )

    def speakers_of(self, set_id: str) -> list[str]:
        cset = next((s for s in self.doc.get("captions") or [] if s["id"] == set_id), None)
        return speaker_names(cset) if cset else []

    def _do_caption_speaker(self, p: dict, t: int):
        if self.span_end and self.span_end > t:  # un tramo: todos los subtítulos que caen en él
            cues = [c for c in self.cues if c["start"] < self.span_end and c["end"] > t]
        else:
            cues = [c for c in [self.cue_at(t)] if c]
        if not cues:
            raise Unmappable("No hay un subtítulo en este punto.")
        wanted = " ".join(str(p.get("speaker") or "").split())
        if not wanted:
            raise Unmappable("No se indicó quién habla en realidad.")
        known = sorted({n for c in cues for n in self.speakers_of(c["set_id"])})
        name = match_speaker(wanted, known)
        if name is None:
            name = wanted
            self.ambiguous.append(
                f"«{wanted}» no es ninguno de los hablantes ({', '.join(known) or 'ninguno'}): se añadirá como hablante nuevo."
            )
        ops, summary, seen = [], [], set()
        for cue in cues:
            key = (cue["set_id"], cue["segment_id"])
            if key in seen or {w.get("speaker") for w in cue["words"]} == {name}:
                continue  # el mismo subtítulo en dos clips, o ya es de esa persona
            seen.add(key)
            ops.append(
                {"op": "caption.speaker", "set_id": cue["set_id"], "segment_id": cue["segment_id"], "speaker": name}
            )
            summary.append(f"Hablante del subtítulo «{cue['text']}»: {cue.get('speaker') or 'sin hablante'} → {name}.")
        if not ops:
            raise Unmappable(f"{'Esos subtítulos ya son' if len(cues) > 1 else 'Ese subtítulo ya es'} de {name}.")
        return ops, summary

    def _graphic_duration(self, p: dict, t: int) -> int:
        """Lo que pide el comentario («durante 5 s»); si no lo dice y es un tramo, el tramo; si no, 4 s."""
        if p.get("seconds"):
            return _flicks(float(p["seconds"]))
        if self.span_end and self.span_end > t:
            return self.span_end - t
        return _flicks(4)

    def _do_add_graphic(self, p: dict, t: int):
        kind = p.get("kind") or "text"
        if kind == "image":
            return self._add_image(p, t)
        if kind == "sticker":
            return self._add_sticker(p, t)
        template = GRAPHICS.get(p.get("template", "title"), GRAPHICS["title"])
        text = (p.get("text") or "").strip()
        if not text:
            raise Unmappable("No se indicó el texto del gráfico.")
        field = {"builtin.graphics.lower-third": "name", "builtin.graphics.card": "title"}.get(template, "text")
        params = self.graphic_params(template, {field: text[:60]})
        edit = {
            "op": "graphic.add", "start": t, "duration": _flicks(float(p.get("seconds") or 4)),
            "template": {"id": template, "params": params}, "origin": "ai_suggested",
        }  # fmt: skip
        return [edit], [f"Gráfico «{template.rsplit('.', 1)[-1]}» con el texto «{text}» ({p.get('seconds') or 4:g} s)."]

    def _add_image(self, p: dict, t: int):
        """Una imagen IMPORTADA al proyecto (adjunta al comentario), como gráfico encima del vídeo en el tramo."""
        media = next((m for m in self.doc["media"] if m["id"] == p.get("media_id")), None)
        if media is None or media.get("kind") != "image":
            raise Unmappable("La imagen adjunta ya no está en el proyecto: vuelve a adjuntarla.")
        position = p.get("position") or "center"
        x, y = POSITION_XY[position]
        height = 0.9 if position == "center" else 0.32  # centrada ocupa casi todo el alto; en una esquina, un tercio
        duration = self._graphic_duration(p, t)
        node = {"id": "img", "type": "image", "src": f"media:{media['id']}", "x": x, "y": y, "height": height,
                "fit": "contain"}  # fmt: skip
        scene = {"schema_version": 1, "nodes": [node]}
        name = Path(media.get("path") or "imagen").name
        edit = {"op": "graphic.add", "start": t, "duration": duration, "scene": scene, "name": f"Imagen: {name}"[:80],
                "origin": "ai_suggested"}  # fmt: skip
        return [edit], [f"Imagen «{name}» {POSITION_LABELS[position]} durante {_secs(duration):.1f} s."]

    def _add_sticker(self, p: dict, t: int):
        template = p.get("template")
        key = STICKER_BY_TEMPLATE.get(template or "")
        if key is None:
            raise Unmappable("No se indicó qué sticker poner.")
        info = STICKERS[key]
        params: dict = {}
        position = p.get("position")
        where = ""
        if position and info["positionable"]:
            params["x"], params["y"] = POSITION_XY[position]
            where = f" {POSITION_LABELS[position]}"
        elif position:
            self.ambiguous.append(f"El sticker «{info['label']}» tiene un sitio fijo: no se puede poner {POSITION_LABELS[position]}.")  # fmt: skip
        duration = self._graphic_duration(p, t)
        edit = {"op": "graphic.add", "start": t, "duration": duration,
                "template": {"id": template, "params": self.graphic_params(template, params)}, "origin": "ai_suggested"}  # fmt: skip
        return [edit], [f"Sticker «{info['label']}»{where} durante {_secs(duration):.1f} s."]

    def _do_speed(self, p: dict, t: int):
        _tr, clip = self.one_clip(t, ("video",), "video")
        factor = max(0.25, min(4.0, float(p.get("factor", 1.25))))
        if span := self._span(t):  # etapa 12: solo el tramo del comentario
            end = min(span[1], clip_end(clip))
            return (
                [{"op": "clip.range_effect", "clip_id": clip["id"], "start": t, "end": end, "kind": "speed", "value": factor}],
                [f"Velocidad {factor:g}× solo en el tramo de {_secs(t):.2f} s a {_secs(end):.2f} s."],
            )  # fmt: skip
        return [{"op": "clip.speed", "clip_id": clip["id"], "speed": factor, "ripple": True}], [
            f"Velocidad del clip: {factor:g}×."
        ]

    def _do_zoom(self, p: dict, t: int):
        _tr, clip = self.one_clip(t, ("video",), "video")
        amount = max(1.0, min(4.0, float(p.get("amount", 1.3))))
        return [{"op": "clip.update", "clip_id": clip["id"], "params": {"zoom": amount}}], [
            f"Zoom del clip: {amount:g}× centrado."
        ]

    def _do_fade(self, p: dict, t: int):
        found = self.media_clips(t)
        if not found:
            raise Unmappable("No hay ningún clip en este punto.")
        _tr, clip = found[0]
        seconds = min(float(p.get("seconds", 1.0)), _secs(clip["duration"]) / 2)
        key = "fade_out" if p.get("edge") == "out" else "fade_in"
        return [{"op": "clip.update", "clip_id": clip["id"], "params": {key: _flicks(seconds)}}], [
            f"Fundido de {'salida' if key == 'fade_out' else 'entrada'} de {seconds:.1f} s."
        ]

    def _do_split(self, p: dict, t: int):
        found = self.media_clips(t)
        if not found:
            raise Unmappable("No hay ningún clip en este punto.")
        if t <= found[0][1]["timeline_start"] or t >= clip_end(found[0][1]):
            raise Unmappable("El punto cae en el borde de un clip: no hay nada que dividir.")
        return [{"op": "clip.split", "time": t, "clip_ids": [c["id"] for _tr, c in found]}], [
            f"Dividir {len(found)} clip(s) en {_secs(t):.2f} s."
        ]

    def _do_transition(self, p: dict, t: int):
        reach = _flicks(1.0)
        best = None
        for track in self.doc["timeline"]["tracks"]:
            if track["kind"] != "video" or track.get("locked"):
                continue
            clips = sorted(track["clips"], key=lambda c: c["timeline_start"])
            for prev, clip in zip(clips, clips[1:], strict=False):
                if clip_end(prev) == clip["timeline_start"] and abs(clip["timeline_start"] - t) <= reach:
                    if best is None or abs(clip["timeline_start"] - t) < abs(best["timeline_start"] - t):
                        best = clip
        if best is None:
            raise Unmappable("No hay un corte entre dos clips pegados cerca de este punto.")
        plugin = TRANSITIONS.get(p.get("kind", "crossfade"), TRANSITIONS["crossfade"])
        seconds = float(p.get("seconds", 0.5))
        return (
            [{"op": "transition.set", "clip_id": best["id"], "plugin": plugin, "duration": _flicks(seconds)}],
            [
                f"Transición «{plugin.rsplit('.', 1)[-1]}» de {seconds:g} s en el corte de {_secs(best['timeline_start']):.2f} s."
            ],
        )

    def _do_none(self, p: dict, t: int):
        return [], ["Solo se anota: no hay cambios que aplicar."]


# ---- Propuesta ----------------------------------------------------------------------------------------------------------


def _tracks_overlapped(doc: dict, ranges: list[tuple[int, int]]) -> set[str]:
    return {
        t["id"] for t in doc["timeline"]["tracks"] for c in t["clips"]
        if any(c["timeline_start"] < hi and clip_end(c) > lo for lo, hi in ranges)
    }  # fmt: skip


def build_proposal(planner: Planner, comment: dict, interp: Interpretation, t: int | None = None) -> dict:
    """Propuesta (dict serializable) para un comentario ya interpretado. Si no se puede aplicar, queda `blocked` con el motivo."""
    doc = planner.doc
    when = comment["time"] if t is None else t
    proposal: dict = {
        "id": uuid.uuid4().hex[:12], "comment_id": comment["id"], "created_at": _now(), "status": "proposed",
        "comment_text": comment["text"], "time": when, "interpretation": interp.to_dict(), "ops": [], "summary": [],
        "blocked_reason": None, "flags": {"destructive": False, "ambiguous": False, "multi_track": False},
        "needs_confirmation": False, "confirm_reasons": [], "impact": {}, "applied": None, "preview": None,
    }  # fmt: skip
    if comment.get("orphaned"):
        proposal.update(
            status="blocked", blocked_reason="La sección señalada por el comentario ya no está en el montaje."
        )
        return proposal
    if t is None and comment.get("end", 0) > when:
        planner.span_end = comment["end"]
    try:
        ops, summary = planner.plan(interp, when)
        result = None
        if ops:
            result, new_doc = apply_steps(doc, [edit_step(e) for e in ops], f"Comentario: {comment['text'][:40]}")
    except Unmappable as exc:
        proposal.update(status="blocked", blocked_reason=str(exc))
        return proposal
    except VeditError as exc:
        proposal.update(status="blocked", blocked_reason=exc.user_message)
        return proposal
    proposal["ops"], proposal["summary"] = ops, summary

    removed = sum(hi - lo for lo, hi in planner.removed_ranges)
    destructive = removed > _flicks(planner.confirm_over_s) or any(
        e["op"] in ("clip.delete", "track.remove") for e in ops
    )
    tracks = _tracks_overlapped(doc, planner.removed_ranges) if planner.removed_ranges else set()
    if not planner.removed_ranges:
        for e in ops:
            if "clip_id" in e or "clip_ids" in e:
                ids = set(e.get("clip_ids") or [e["clip_id"]])
                tracks |= {t_["id"] for t_ in doc["timeline"]["tracks"] if any(c["id"] in ids for c in t_["clips"])}
    multi = len(tracks) >= 2
    ambiguous = (
        bool(planner.ambiguous)
        or interp.confidence < CONFIDENCE_FLOOR
        or bool(interp.question)
        or interp.intent == "none"
    )
    reasons = []
    if destructive:
        reasons.append(f"Quita {_secs(removed):.1f} s de material (más de {planner.confirm_over_s:g} s).")
    if multi:
        reasons.append(f"Afecta a {len(tracks)} pistas a la vez.")
    if ambiguous:
        reasons += planner.ambiguous or ([interp.question] if interp.question else [])
        if interp.confidence < CONFIDENCE_FLOOR:
            reasons.append(f"La interpretación tiene poca seguridad ({interp.confidence:.0%}).")
    proposal["flags"] = {"destructive": destructive, "ambiguous": ambiguous, "multi_track": multi}
    proposal["needs_confirmation"] = bool(ops) and bool(reasons)
    proposal["confirm_reasons"] = reasons
    proposal["impact"] = {
        "removed_s": round(_secs(removed), 2),
        "timeline_before_s": round(_secs(timeline_end(doc)), 2),
        "timeline_after_s": round(_secs(timeline_end(new_doc)), 2) if ops else round(_secs(timeline_end(doc)), 2),
        "tracks": len(tracks), "operations": len(ops), "changes": [r["label"] for r in (result.info["results"] if result else [])],
    }  # fmt: skip
    if not ops:
        proposal["status"] = "note"
    return proposal


__all__ = ["Planner", "Unmappable", "build_proposal"]
