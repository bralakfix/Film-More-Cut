"""Exportar un tramo del montaje: entrada y salida, o el tramo que ocupan los clips seleccionados (exportación E1).

Mismo método que «guardar fotograma» (snapshot): se compone solo lo que se ve u oye en el tramo (y los clips que forman
una transición con ello). A un clip que empieza mucho antes se le quita el principio como al dividirlo, dejando `LEAD` de
margen para los filtros que miran fotogramas anteriores, salvo que eso cambie el resultado (un fundido de entrada o una
transición de entrada que aún no han terminado). El plan compone desde `origin` y descarta lo anterior a la entrada en el
propio grafo (`trim`/`atrim`): el archivo empieza exactamente en la entrada, con imagen y sonido alineados.
"""

from __future__ import annotations

import copy
from fractions import Fraction
from pathlib import Path

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from .. import automation
from ..captions import project_cues
from ..plugins import PluginCatalog
from ..timeline.model import Grid, clip_end, media_by_id, speed_of, timeline_end
from .plan import RenderPlan, build_plan
from .profiles import ExportSettings

F = tb.FLICKS_PER_SECOND
LEAD = 2 * F  # parte del clip que se conserva antes de lo que importa (filtros que miran fotogramas anteriores)


def cut_head(clip: dict, new_start: int, media: dict | None) -> dict:
    """El clip sin lo que hay antes de `new_start` (igual que la mitad derecha al dividirlo)."""
    cut = new_start - clip["timeline_start"]
    out = copy.deepcopy(clip)
    if media is None or media["kind"] != "image":
        out["source_in"] = clip.get("source_in", 0) + int(cut * speed_of(clip))
    out["timeline_start"] = new_start
    out["duration"] = clip["duration"] - cut
    if clip.get("automation"):
        sliced = {k: automation.slice_points(v, cut, clip["duration"]) for k, v in clip["automation"].items()}
        sliced = {k: v for k, v in sliced.items() if v}
        if sliced:
            out["automation"] = sliced
        else:
            out.pop("automation", None)
    (out.get("params") or {}).pop("fade_in", None)
    out.pop("transition", None)  # la transición de entrada era del principio que se quita
    return out


def check_range(doc: dict, start: int, end: int) -> tuple[int, int]:
    """El tramo ajustado a la rejilla de fotogramas del proyecto; error si queda fuera del montaje o vacío."""
    grid = Grid.of(doc)
    total = timeline_end(doc)
    start, end = grid.snap(start), min(grid.snap(end), total)
    if start < 0 or start >= total:
        raise VeditError("export.bad_range", "La entrada del tramo está fuera del montaje.")
    if end - start < grid.frame:
        raise VeditError("export.bad_range", "El tramo a exportar debe durar al menos un fotograma.")
    return start, end


def _incoming(clips: list[dict], i: int) -> int:
    """Duración (flicks) de la transición de entrada del clip `i`, si la hay y los clips son contiguos."""
    spec = clips[i].get("transition")
    if not spec or i == 0 or clip_end(clips[i - 1]) != clips[i]["timeline_start"]:
        return 0
    return int(Fraction(spec["duration"]))


def excerpt_document(doc: dict, start: int, end: int) -> tuple[dict, int]:
    """(documento con solo lo que hace falta para [start, end), desplazado para empezar en 0; instante del montaje en que
    empieza ese documento). `start - origin` es lo que hay que descartar al principio."""
    grid = Grid.of(doc)
    media = media_by_id(doc)
    kept: dict[str, list[dict]] = {}
    for track in doc["timeline"]["tracks"]:
        clips = sorted(track["clips"], key=lambda c: c["timeline_start"])
        # Primer instante del montaje que importa de cada clip que hace falta.
        need = {i: max(start, c["timeline_start"]) for i, c in enumerate(clips)
                if c["timeline_start"] < end and clip_end(c) > start}  # fmt: skip
        pending = sorted(need)
        while pending:
            i = pending.pop()
            c = clips[i]
            fade = (c.get("params") or {}).get("fade_in", 0)
            trans = _incoming(clips, i)
            if need[i] - c["timeline_start"] > max(fade, trans) + LEAD:
                continue  # se le quitará el principio: su transición de entrada ya no cuenta
            if trans and need.get(i - 1, end) > c["timeline_start"] - trans:  # el clip anterior forma la transición
                need[i - 1] = c["timeline_start"] - trans
                pending.append(i - 1)
        last = max(need, default=-1)
        if 0 <= last < len(clips) - 1 and _incoming(clips, last + 1):
            need[last + 1] = clips[last + 1]["timeline_start"]  # su transición empieza antes de la salida
        selected = []
        for i in sorted(need):
            c = clips[i]
            fade = (c.get("params") or {}).get("fade_in", 0)
            if need[i] - c["timeline_start"] > max(fade, _incoming(clips, i)) + LEAD:
                c = cut_head(c, grid.snap(need[i] - LEAD), media.get(c.get("media_id")))
            selected.append(c)
        kept[track["id"]] = selected
    starts = [c["timeline_start"] for clips in kept.values() for c in clips]
    origin = min([start, *starts])
    tracks = [
        {**t, "clips": [{**c, "timeline_start": c["timeline_start"] - origin} for c in kept[t["id"]]]}
        for t in doc["timeline"]["tracks"]
    ]
    return {**doc, "timeline": {**doc["timeline"], "tracks": tracks}}, origin


def _clamp_cue(cue: dict, start: int, end: int) -> dict:
    """Subtítulo desplazado al tramo (0 = entrada) y recortado a sus bordes."""
    length = end - start

    def at(t: int) -> int:
        return min(max(t - start, 0), length)

    words = [{**w, "start": at(w["start"]), "end": at(w["end"])} for w in cue["words"] if w["end"] > start and w["start"] < end]
    return {**cue, "start": at(cue["start"]), "end": at(cue["end"]), "clip_start": cue["clip_start"] - start,
            "offset": cue["offset"] - start, "words": words}  # fmt: skip


def excerpt_cues(doc: dict, start: int, end: int) -> list[dict]:
    return [_clamp_cue(c, start, end) for c in project_cues(doc) if c["end"] > start and c["start"] < end]


def build_excerpt_plan(
    doc: dict,
    settings: ExportSettings,
    start: int,
    end: int,
    media_paths: dict[str, Path] | None = None,
    fonts_dir: Path | None = None,
    catalog: PluginCatalog | None = None,
) -> RenderPlan:
    """Plan de exportación de [start, end) del montaje (instantes ya ajustados con `check_range`)."""
    window, origin = excerpt_document(doc, start, end)
    wants_cues = settings.subtitles != "none" or bool(settings.sidecars)
    markers = [{**m, "time": m["time"] - start} for m in doc["timeline"].get("markers") or [] if start <= m["time"] < end]
    return build_plan(
        window, settings, media_paths, fonts_dir, catalog, duration_flicks=end - origin, lead_flicks=start - origin,
        cues=excerpt_cues(doc, start, end) if wants_cues else None, markers=markers,
    )  # fmt: skip


__all__ = ["LEAD", "build_excerpt_plan", "check_range", "cut_head", "excerpt_cues", "excerpt_document"]
