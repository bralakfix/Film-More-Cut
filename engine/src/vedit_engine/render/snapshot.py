"""Guardar el fotograma del cabezal como PNG (Fase 10b).

Se usa el MISMO plan que la exportación (color, efectos, máscaras, transformaciones, gráficos, estabilización y
subtítulos grabados), así que la imagen es la de la exportación en ese instante. Para no renderizar desde el principio
del montaje se toma una ventana: solo los clips de imagen que cubren el instante (y los que forman una transición con
ellos), desplazados para que la ventana empiece en 0; a un clip que empieza mucho antes se le quita el principio (como
al dividirlo), salvo que eso cambie la imagen (fundido de entrada aún en curso o transición de entrada).
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from ..captions import project_cues
from ..graphics import render_frames
from ..media import ffmpeg
from ..timeline.model import Grid, clip_end, media_by_id, timeline_end
from .excerpt import LEAD
from .excerpt import cut_head as _cut_head
from .plan import VIDEO_TRACKS, _secs, build_plan
from .profiles import ExportSettings
from .runner import unique_path
from .segments import shift_cue

F = tb.FLICKS_PER_SECOND


def window_document(doc: dict, time: int) -> tuple[dict, int]:
    """(documento con solo lo que se ve en `time`, desplazado a 0; instante en que empieza la ventana)."""
    grid = Grid.of(doc)
    media = media_by_id(doc)
    keep: dict[str, list[dict]] = {}
    for track in doc["timeline"]["tracks"]:
        if track["kind"] not in VIDEO_TRACKS or track.get("hidden"):
            continue
        clips = sorted(track["clips"], key=lambda c: c["timeline_start"])
        chosen = {i for i, c in enumerate(clips) if c["timeline_start"] <= time < clip_end(c)}
        for i in list(chosen):  # los dos lados de una transición
            if clips[i].get("transition") and i > 0:
                chosen.add(i - 1)
            if i + 1 < len(clips) and clips[i + 1].get("transition") and clip_end(clips[i]) == clips[i + 1]["timeline_start"]:
                chosen.add(i + 1)
        selected = []
        for i in sorted(chosen):
            c = clips[i]
            in_transition = c.get("transition") or (i + 1 in chosen and clips[i + 1].get("transition"))
            fade = (c.get("params") or {}).get("fade_in", 0)
            start = grid.snap(max(c["timeline_start"], time - LEAD))
            if start > c["timeline_start"] and not in_transition and time - c["timeline_start"] > fade + LEAD:
                c = _cut_head(c, start, media.get(c.get("media_id")))
            selected.append(c)
        keep[track["id"]] = selected
    starts = [c["timeline_start"] for clips in keep.values() for c in clips]
    origin = grid.snap(min(starts)) if starts else grid.snap(time)
    tracks = []
    for track in doc["timeline"]["tracks"]:
        if track["id"] in keep:
            clips = [{**c, "timeline_start": c["timeline_start"] - origin} for c in keep[track["id"]]]
            tracks.append({**track, "clips": clips})
    return {**doc, "timeline": {**doc["timeline"], "tracks": tracks}, "captions": doc.get("captions", [])}, origin


def save_frame(
    doc: dict, time: int, out_dir: Path, temp_dir: Path, name: str, *, burn_captions: bool = True,
    fonts_dir: Path | None = None, scene_cache: Path | None = None, scene_runner=None, full: bool = False,
) -> Path:  # fmt: skip
    """Escribe en `out_dir` un PNG del fotograma del montaje en `time` (a la resolución del proyecto) y devuelve su ruta.
    `full=True` renderiza desde el principio (solo para comprobar la ventana en las pruebas)."""
    grid = Grid.of(doc)
    time = grid.snap(time)
    if not 0 <= time < timeline_end(doc):
        raise VeditError("frame.out_of_range", "El cabezal está fuera del montaje.")
    all_cues = project_cues(doc) if burn_captions else []
    if full:
        window, origin = doc, 0
        cues = all_cues
    else:
        window, origin = window_document(doc, time)
        cues = [shift_cue(c, origin) for c in all_cues if c["end"] > origin and c["start"] <= time]
    s = doc["settings"]
    settings = ExportSettings(s["width"], s["height"], None, "libx264", "high", "contain",
                              subtitles="burn" if cues else "none")  # fmt: skip
    plan = build_plan(
        window, settings, fonts_dir=fonts_dir, audio=False, duration_flicks=time - origin + grid.frame,
        cues=cues or None,
    )  # fmt: skip
    out_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)
    final = unique_path(out_dir, name, ".png")
    temp: list[Path] = []

    def write(suffix: str, data: bytes) -> Path:
        fd, path = tempfile.mkstemp(suffix=suffix, dir=temp_dir)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        temp.append(Path(path))
        return Path(path)

    try:
        masks = [write(".pgm", m) for m in plan.mask_files]
        luts = [write(".cube", t.encode("utf-8")) for t in plan.lut_files]
        ass = write(".ass", plan.ass_text.encode("utf-8")) if plan.ass_text else None
        kwargs = {"runner": scene_runner} if scene_runner else {}
        scenes = [render_frames(job, scene_cache or temp_dir / "scenes", **kwargs) for job in plan.scene_jobs]
        run_plan = plan.with_aux([], masks, scenes) if (masks or scenes) else plan
        script = write(".txt", plan.filter_script(ass, "", luts).encode("utf-8"))
        args: list[str] = []
        for part in run_plan.inputs:
            args += part
        # El fotograma que empieza en `time`: el primero con marca ≥ medio fotograma antes (sin errores de redondeo).
        seek = _secs(time - origin - grid.frame // 2)
        args += ["-/filter_complex", str(script), "-map", "[vout]", "-ss", seek, "-frames:v", "1", "-update", "1",
                 "-c:v", "png", "-pix_fmt", "rgb24", "-f", "image2", str(final)]  # fmt: skip
        ffmpeg.run_with_progress(args, None, lambda _f: None, lambda _p: None)
    finally:
        for p in temp:
            p.unlink(missing_ok=True)
    if not final.is_file() or final.stat().st_size == 0:
        raise VeditError("frame.failed", "No se pudo guardar el fotograma.")
    return final
