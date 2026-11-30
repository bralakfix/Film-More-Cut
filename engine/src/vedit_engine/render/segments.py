"""Exportación por segmentos con caché (M18, Fase 8).

Un montaje largo se parte en trozos de video en los puntos donde un corte es SEGURO (ningún clip de video o gráfico, ninguna
transición ni ningún subtítulo grabado cruza ese instante). Cada trozo se codifica por separado con los ajustes finales y se
guarda en una caché por contenido: al volver a exportar solo se recodifican los trozos que cambiaron. El audio se mezcla y
normaliza de una vez (es barato y así la sonoridad es la de todo el montaje); al final se pegan los trozos sin recodificar
y se les añade el audio.

La clave de un trozo es un resumen de TODO lo que determina sus píxeles: el grafo de filtros, las entradas (con la huella
del medio en vez de su ruta), las tablas de color, las máscaras, los gráficos, los subtítulos y las fuentes, los argumentos
del codificador y la versión de FFmpeg. Si algo de eso cambia, la clave cambia.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from ..cache import ContentCache
from ..captions import project_cues
from ..graphics import render_frames
from ..media import ffmpeg
from ..plugins import PluginCatalog
from ..timeline.model import clip_end, timeline_end
from . import loudness
from .plan import VIDEO_TRACKS, RenderPlan, _secs, build_plan
from .profiles import ExportSettings, encoder_args
from .runner import FreeBytes, OnProcess, Progress, _free, check_space, unique_path, verify_output

F = tb.FLICKS_PER_SECOND
SEGMENT_VERSION = 1  # súbelo si cambia cómo se parte o se pega: invalida la caché de segmentos
MIN_SEGMENT_S = 8.0
TARGET_SEGMENT_S = 30.0
AUTO_MIN_TIMELINE_S = 90.0  # por debajo de esto, «auto» exporta de una vez (no compensa partir)
SEGMENT_QUOTA_BYTES = 20 * 2**30
SEGMENT_KIND = "segments"
AUDIO_KIND = "audio"


@dataclass(frozen=True)
class Segment:
    start: int
    end: int

    @property
    def duration(self) -> int:
        return self.end - self.start


def _fps(doc: dict, settings: ExportSettings) -> Fraction:
    return settings.fps or Fraction(doc["settings"]["fps"]["num"], doc["settings"]["fps"]["den"])


def _burned_cues(doc: dict, settings: ExportSettings) -> list[dict]:
    return project_cues(doc) if settings.subtitles == "burn" else []


def cut_candidates(doc: dict, settings: ExportSettings) -> list[int]:
    """Instantes (flicks, en la rejilla de fotogramas) donde se puede cortar el video sin cambiar ningún píxel."""
    fps = _fps(doc, settings)
    total = timeline_end(doc)
    open_spans: list[tuple[int, int]] = []  # (inicio, fin) abiertos: no se puede cortar dentro
    closed_spans: list[tuple[int, int]] = []  # cerrados: tampoco en los extremos (transiciones)
    points = {0, total}
    frame = Fraction(F) / fps
    for track in doc["timeline"]["tracks"]:
        if track["kind"] not in VIDEO_TRACKS or track.get("hidden"):
            continue
        for clip in track["clips"]:
            start, end = clip["timeline_start"], clip_end(clip)
            open_spans.append((start, end))
            points.update((start, end))
            spec = clip.get("transition")
            if spec:
                reach = round(
                    max(2, round(Fraction(spec["duration"]) / frame)) * frame
                )  # ventana ≤ duración a cada lado
                closed_spans.append((start - reach, start + reach))
    for cue in _burned_cues(doc, settings):
        open_spans.append((cue["start"], cue["end"]))

    def blocked(t: int) -> bool:
        return any(a < t < b for a, b in open_spans) or any(a <= t <= b for a, b in closed_spans)

    def on_grid(t: int) -> bool:
        return (Fraction(t) * fps) % F == 0

    return sorted(t for t in points if 0 <= t <= total and on_grid(t) and (t in (0, total) or not blocked(t)))


def plan_segments(
    doc: dict, settings: ExportSettings, min_s: float = MIN_SEGMENT_S, target_s: float = TARGET_SEGMENT_S
) -> list[Segment]:
    """Parte el montaje en trozos de entre `min_s` y `target_s` segundos (más largos si no hay un punto seguro)."""
    total = timeline_end(doc)
    if total <= 0:
        return []
    candidates = cut_candidates(doc, settings)
    lo, hi = round(min_s * F), round(target_s * F)
    cuts = [0]
    while cuts[-1] < total:
        last = cuts[-1]
        options = [c for c in candidates if c > last]
        inside = [c for c in options if lo <= c - last <= hi]
        if inside:
            nxt = max(inside)
        else:
            beyond = [c for c in options if c - last > hi]
            short = [c for c in options if c - last < lo]
            nxt = min(beyond) if beyond else (total if not short or total - last >= lo else total)
        cuts.append(min(nxt, total))
    if len(cuts) > 2 and cuts[-1] - cuts[-2] < lo:  # un último trozo muy corto se une al anterior
        cuts.pop(-2)
    return [Segment(a, b) for a, b in zip(cuts, cuts[1:], strict=False)]


def should_segment(doc: dict, settings: ExportSettings) -> list[Segment] | None:
    """Los segmentos a usar, o None si conviene exportar de una vez («off», o «auto» en un montaje corto o sin cortes seguros)."""
    mode = getattr(settings, "segments", "auto")
    if mode == "off" or getattr(settings, "container", "mp4") != "mp4":
        return None  # los trozos se unen como MP4; el resto de formatos se exporta de una vez
    segments = plan_segments(doc, settings)
    if len(segments) < 2:
        return None
    if mode == "auto" and timeline_end(doc) < AUTO_MIN_TIMELINE_S * F:
        return None
    return segments


# ---- Documento y subtítulos de un segmento ---------------------------------------------------------------------------


def segment_document(doc: dict, seg: Segment) -> dict:
    """El montaje reducido a un trozo: solo las pistas de video y gráficos, con los clips de ese trozo desplazados a 0."""
    tracks = []
    for track in doc["timeline"]["tracks"]:
        if track["kind"] not in VIDEO_TRACKS or track.get("hidden"):
            continue
        clips = [
            {**c, "timeline_start": c["timeline_start"] - seg.start}
            for c in track["clips"]
            if c["timeline_start"] >= seg.start and clip_end(c) <= seg.end
        ]
        tracks.append({**track, "clips": clips})
    return {**doc, "timeline": {**doc["timeline"], "tracks": tracks}, "captions": []}


def shift_cue(cue: dict, by: int) -> dict:
    return {
        **cue,
        "start": cue["start"] - by,
        "end": cue["end"] - by,
        "clip_start": cue["clip_start"] - by,
        "offset": cue["offset"] - by,
        "words": [{**w, "start": w["start"] - by, "end": w["end"] - by} for w in cue["words"]],
    }


def _segment_cues(cues: list[dict], seg: Segment) -> list[dict]:
    return [shift_cue(c, seg.start) for c in cues if c["start"] >= seg.start and c["end"] <= seg.end]


# ---- Clave de la caché -------------------------------------------------------------------------------------------------


def _fonts_signature(fonts_dir: Path | None) -> str:
    if fonts_dir is None or not fonts_dir.is_dir():
        return ""
    items = sorted((str(p.relative_to(fonts_dir)), p.stat().st_size) for p in fonts_dir.rglob("*") if p.is_file())
    return hashlib.sha256(json.dumps(items).encode()).hexdigest()[:16]


def segment_key(plan: RenderPlan, media: dict[str, str], settings: ExportSettings, fonts_sig: str) -> str:
    """Resumen de todo lo que determina los píxeles del trozo (ver la descripción del módulo)."""

    def arg(a: str) -> str:
        return f"fp:{media[a]}" if a in media else a

    blob = {
        "v": SEGMENT_VERSION,
        "graph": plan.filter_graph,
        "inputs": [[arg(a) for a in part] for part in plan.inputs],
        "luts": plan.lut_files,
        "masks": [hashlib.sha256(m).hexdigest() for m in plan.mask_files],
        "scenes": [j.key for j in plan.scene_jobs],
        "ass": plan.ass_text,
        "fonts": fonts_sig if plan.ass_text else "",
        "encoder": encoder_args(settings),
        "size": [plan.width, plan.height],
        "fps": str(plan.fps),
        "duration": plan.duration_flicks,
        "ffmpeg": ffmpeg.version(),
    }
    return hashlib.sha256(json.dumps(blob, sort_keys=True).encode()).hexdigest()[:32]


def audio_key(plan: RenderPlan, media: dict[str, str]) -> str:
    """Resumen de todo lo que determina el audio del montaje (mezcla, procesado, sonoridad y codificación)."""

    def arg(a: str) -> str:
        return f"fp:{media[a]}" if a in media else a

    s = plan.settings
    blob = {
        "v": SEGMENT_VERSION,
        "graph": plan.filter_graph,
        "inputs": [[arg(a) for a in part] for part in plan.inputs],
        "aux": [hashlib.sha256(d).hexdigest() for d in plan.aux_files],
        "loudness": [s.loudness_lufs, s.true_peak_db, s.loudness_lra],
        "audio": [s.audio_bitrate_kbps, plan.output_sample_rate, s.audio_channels],
        "duration": plan.duration_flicks,
        "ffmpeg": ffmpeg.version(),
    }
    return hashlib.sha256(json.dumps(blob, sort_keys=True).encode()).hexdigest()[:32]


# ---- Ejecución ---------------------------------------------------------------------------------------------------------


class _Temp:
    """Archivos temporales de una exportación (se borran al terminar)."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.files: list[Path] = []

    def text(self, suffix: str, prefix: str, content: str) -> Path:
        return self.data(suffix, prefix, content.encode("utf-8"))

    def data(self, suffix: str, prefix: str, content: bytes) -> Path:
        fd, name = tempfile.mkstemp(suffix=suffix, prefix=prefix, dir=self.directory)
        with os.fdopen(fd, "wb") as f:
            f.write(content)
        path = Path(name)
        self.files.append(path)
        return path

    def reserve(self, suffix: str, prefix: str) -> Path:
        fd, name = tempfile.mkstemp(suffix=suffix, prefix=prefix, dir=self.directory)
        os.close(fd)
        path = Path(name)
        self.files.append(path)
        return path

    def cleanup(self) -> None:
        for p in self.files:
            p.unlink(missing_ok=True)


def _render_segment(
    plan: RenderPlan, temp: _Temp, scene_cache: Path, scene_runner, progress: Progress, on_process: OnProcess
) -> Path:
    """Codifica un trozo (con sus gráficos, máscaras, tablas de color y subtítulos) a un archivo temporal."""
    kwargs = {"runner": scene_runner} if scene_runner else {}
    scene_dirs = [render_frames(job, scene_cache, **kwargs) for job in plan.scene_jobs]
    masks = [temp.data(".pgm", "mask-", m) for m in plan.mask_files]
    luts = [temp.text(".cube", "lut-", t) for t in plan.lut_files]
    ass = temp.text(".ass", "subs-", plan.ass_text) if plan.ass_text else None
    run_plan = plan.with_aux([], masks, scene_dirs) if (masks or scene_dirs) else plan
    script = temp.text(".txt", "filter-", plan.filter_script(ass, "", luts))
    out = temp.reserve(".mp4", "seg-")
    ffmpeg.run_with_progress(run_plan.ffmpeg_args(script, out), plan.duration_flicks, progress, on_process)
    probe = ffmpeg.run(
        [ffmpeg.find_ffmpeg().ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out],
        timeout=60,
    )
    try:
        got = float(probe.stdout.strip())
    except ValueError:
        got = 0.0
    if abs(got - plan.duration_flicks / F) > 1.5 / float(plan.fps):
        raise VeditError(
            "render.segment_failed", "Un trozo del montaje salió con una duración distinta de la esperada.",
            f"{got:.3f} s frente a {plan.duration_flicks / F:.3f} s",
        )  # fmt: skip
    decode = ffmpeg.run([ffmpeg.find_ffmpeg().ffmpeg, "-v", "error", "-i", out, "-f", "null", "-"], timeout=600)
    if (
        decode.returncode != 0 or decode.stderr.strip()
    ):  # se comprueba UNA vez, al crear el trozo; después sale de la caché
        raise VeditError(
            "render.segment_failed",
            "Un trozo del montaje no se decodifica bien.",
            (decode.stderr.strip().splitlines() or [""])[0][:160],
        )
    return out


def _concat_list(paths: list[Path]) -> str:
    return "".join("file '" + str(p).replace("\\", "/").replace("'", "'\\''") + "'\n" for p in paths)


def run_segmented_export(  # noqa: PLR0913, PLR0915
    doc: dict,
    settings: ExportSettings,
    segments: list[Segment],
    exports_dir: Path,
    temp_dir: Path,
    name: str,
    cache: ContentCache,
    progress: Progress = lambda _f: None,
    on_process: OnProcess = lambda _p: None,
    free: FreeBytes = _free,
    scene_cache: Path | None = None,
    scene_runner=None,
    fonts_dir: Path | None = None,
    catalog: PluginCatalog | None = None,
    media_paths: dict[str, Path] | None = None,
) -> dict:
    """Exporta por segmentos. Devuelve el mismo informe que `run_export`, más `segments` con los aciertos de caché."""
    t0 = time.perf_counter()
    exports_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)
    catalog = catalog or PluginCatalog.load()
    audio_plan = build_plan(doc, settings, media_paths, fonts_dir, catalog, video=False)
    estimated = check_space(audio_plan, exports_dir, free)
    final = unique_path(exports_dir, name)
    partial = final.with_name(final.name + ".partial")
    scene_cache = scene_cache or (temp_dir / "scenes")
    fingerprints = {str((media_paths or {}).get(m["id"]) or Path(m["path"])): m["fingerprint"] for m in doc["media"]}
    fonts_sig = _fonts_signature(audio_plan.fonts_dir) if settings.subtitles == "burn" else ""
    seg_settings = replace(
        settings, sidecars=(), loudness_lufs=None, subtitles="burn" if settings.subtitles == "burn" else "none"
    )
    cues = _burned_cues(doc, settings)
    total = audio_plan.duration_flicks
    audio_share = 0.1 if audio_plan.has_audio else 0.0
    video_share = 1.0 - audio_share - 0.04
    done_flicks = 0
    stats = {
        "total": len(segments),
        "cached": 0,
        "rendered": 0,
        "render_s": 0.0,
        "audio_s": 0.0,
        "mux_s": 0.0,
        "verify_s": 0.0,
    }
    temp = _Temp(temp_dir)
    written: list[Path] = []
    keep: set[Path] = set()

    def audio_pass() -> tuple[Path | None, dict | None, bool]:
        """Audio de todo el montaje (con la normalización de sonoridad, si se pidió): de la caché o mezclado ahora."""
        t1 = time.perf_counter()
        try:
            if not audio_plan.has_audio:
                return None, None, False
            akey = audio_key(audio_plan, fingerprints)
            cached_audio, cached_meta = cache.get(AUDIO_KIND, akey, ".mp4"), cache.get(AUDIO_KIND, akey, ".json")
            if (
                cached_audio is not None and cached_meta is not None
            ):  # el audio no cambió: se reutiliza (con su medición)
                return cached_audio, json.loads(cached_meta.read_text(encoding="utf-8"))["measured"], True
            aux_paths = [temp.data(".f32", "env-", data) for data in audio_plan.aux_files]
            run_audio = audio_plan.with_aux(aux_paths) if aux_paths else audio_plan
            measured_here: dict | None = None
            loudnorm_filter = ""
            if settings.loudness_lufs is not None:
                measured_here = loudness.measure_pass(run_audio, temp_dir, on_process)
                loudnorm_filter = loudness.second_pass_filter(measured_here, audio_plan) or ""
            script = temp.text(".txt", "filter-", audio_plan.filter_script(None, loudnorm_filter))
            rendered_audio = temp.reserve(".mp4", "audio-")
            ffmpeg.run_with_progress(run_audio.audio_args(script, rendered_audio), total, lambda _f: None, on_process)
            meta = temp.text(".json", "audio-", json.dumps({"measured": measured_here}))
            cache.commit(meta, AUDIO_KIND, akey, ".json")
            return cache.commit(rendered_audio, AUDIO_KIND, akey, ".mp4"), measured_here, False
        finally:
            audio_seconds[0] = time.perf_counter() - t1

    audio_seconds = [0.0]
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="audio-export")
    audio_job = pool.submit(
        audio_pass
    )  # corre mientras se codifican los trozos de video (no compiten: es casi todo una sola hebra)
    try:
        # 1) Trozos de video: de la caché o codificados ahora.
        parts: list[Path] = []
        for seg in segments:
            seg_doc = segment_document(doc, seg)
            seg_cues = _segment_cues(cues, seg)
            seg_plan_settings = seg_settings if seg_cues else replace(seg_settings, subtitles="none")
            plan = build_plan(
                seg_doc, seg_plan_settings, media_paths, fonts_dir, catalog,
                audio=False, duration_flicks=seg.duration, cues=seg_cues or None,
            )  # fmt: skip
            key = segment_key(plan, fingerprints, seg_settings, fonts_sig)
            hit = cache.get(SEGMENT_KIND, key, ".mp4")
            base = done_flicks

            def seg_progress(f: float, base=base, seg=seg) -> None:
                progress(video_share * (base + f * seg.duration) / total)

            if hit is None:
                t1 = time.perf_counter()
                out = _render_segment(plan, temp, scene_cache, scene_runner, seg_progress, on_process)
                hit = cache.commit(out, SEGMENT_KIND, key, ".mp4")
                stats["rendered"] += 1
                stats["render_s"] += time.perf_counter() - t1
            else:
                stats["cached"] += 1
            keep.add(hit)
            parts.append(hit)
            done_flicks += seg.duration
            progress(video_share * done_flicks / total)
            if audio_job.done() and audio_job.exception() is not None:
                audio_job.result()  # el audio falló: se avisa ya, sin esperar a los trozos que faltan

        # 2) El audio (que se pidió al empezar, en paralelo con los trozos) ya está listo.
        audio_file, measured, stats["audio_cached"] = audio_job.result()
        stats["audio_s"] = round(audio_seconds[0], 2)
        if audio_file is not None:
            keep.update({audio_file, cache.path(AUDIO_KIND, audio_key(audio_plan, fingerprints), ".json")})

        # 3) Pegar: video sin recodificar + audio (+ pista de subtítulos seleccionable).
        listing = temp.text(".txt", "concat-", _concat_list(parts))
        args: list = ["-f", "concat", "-safe", "0", "-i", listing]
        if audio_file is not None:
            args += ["-i", str(audio_file)]
        sub_index = 2 if audio_file is not None else 1
        if audio_plan.subtitle_track:
            srt = temp.text(".srt", "subs-", audio_plan.srt_text or "")
            args += ["-f", "srt", "-i", str(srt)]
        if audio_plan.chapters_text:
            chapters = temp.text(".txt", "chapters-", audio_plan.chapters_text)
            args += ["-f", "ffmetadata", "-i", str(chapters), "-map_chapters", str(sub_index + (1 if audio_plan.subtitle_track else 0))]
        args += ["-map", "0:v"]
        if audio_file is not None:
            args += ["-map", "1:a"]
        if audio_plan.subtitle_track:
            args += ["-map", f"{sub_index}:0", "-c:s", "mov_text", "-metadata:s:s:0", f"language={audio_plan.subtitle_language}",
                     "-disposition:s:0", "default"]  # fmt: skip
        args += ["-c:v", "copy"]
        if audio_file is not None:
            args += ["-c:a", "copy"]
        args += ["-t", _secs(total, floor=True), "-movflags", "+faststart", "-f", "mp4", str(partial)]
        mux_base = video_share + audio_share
        t_mux = time.perf_counter()
        ffmpeg.run_with_progress(args, total, lambda f: progress(mux_base + 0.04 * f), on_process)
        stats["mux_s"] = time.perf_counter() - t_mux

        t_verify = time.perf_counter()
        # El archivo final lleva el video (pegado sin recodificar) y el audio de este plan: se verifican ambos.
        report = verify_output(partial, replace(audio_plan, has_video=True), decode="audio")
        stats["verify_s"] = time.perf_counter() - t_verify
        if measured is not None or (settings.loudness_lufs is not None and audio_plan.has_audio):
            report["loudness"] = loudness.check_result(partial, audio_plan, measured)
        if not report["ok"]:
            raise VeditError(
                "render.verify_failed", "El archivo exportado no pasó la verificación.", " ".join(report["problems"])
            )
        os.replace(partial, final)
        for ext, text in audio_plan.sidecars.items():
            side = final.with_suffix(f".{ext}")
            side.write_text(text, encoding="utf-8")
            written.append(side)
    finally:
        pool.shutdown(wait=True)  # si algo falló o se canceló, el audio ya está parado (se mataron sus procesos)
        temp.cleanup()
        partial.unlink(missing_ok=True)
    cache.evict(SEGMENT_QUOTA_BYTES, protect=keep)
    for k in ("render_s", "audio_s", "mux_s", "verify_s"):
        stats[k] = round(stats[k], 2)
    stats["total_s"] = round(time.perf_counter() - t0, 2)
    report["path"] = str(final)
    report["estimated_bytes"] = estimated
    report["sidecars"] = [str(p) for p in written]
    report["segments"] = stats
    progress(1.0)
    return report


def segment_cache(root: Path) -> ContentCache:
    return ContentCache(root / "render", SEGMENT_QUOTA_BYTES)


__all__ = [
    "AUTO_MIN_TIMELINE_S",
    "Segment",
    "cut_candidates",
    "plan_segments",
    "audio_key",
    "run_segmented_export",
    "segment_cache",
    "segment_document",
    "segment_key",
    "should_segment",
]
