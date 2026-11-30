"""Ejecución de una exportación: espacio, render con progreso, verificación y limpieza."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from ..graphics import render_frames
from ..media import ffmpeg
from . import loudness
from .plan import RenderPlan
from .profiles import AUDIO_CODEC_NAMES, CODEC_NAMES, container_spec

Progress = Callable[[float], None]
OnProcess = Callable[[subprocess.Popen], None]
FreeBytes = Callable[[Path], int]

SPACE_MARGIN = 1 * 2**30  # 1 GiB de margen libre tras la exportación
AAC_FRAME_S = 1024 / 48000  # el último paquete de AAC puede pasarse de la duración


def _free(path: Path) -> int:
    return shutil.disk_usage(path).free


def estimate_bytes(plan: RenderPlan) -> int:
    """Estimación generosa del tamaño del archivo (para rechazar a tiempo, no para predecir)."""
    seconds = plan.duration_flicks / tb.FLICKS_PER_SECOND
    if not plan.has_video:
        video_kbps = 0.0
    elif plan.settings.bitrate_kbps:
        video_kbps = plan.settings.bitrate_kbps * 1.5
    elif plan.settings.container == "nested":
        video_kbps = 400_000 * (plan.width * plan.height) / (1920 * 1080)  # FFV1 con alfa: sin pérdida, muy grande
    else:
        video_kbps = 16_000 * (plan.width * plan.height) / (1920 * 1080)  # ~16 Mb/s a 1080p
    if plan.settings.container == "gif":
        video_kbps *= 4  # un GIF pesa mucho más que un vídeo comprimido
    # Sin pérdida: WAV estéreo de 16 bits a 48 kHz son 1536 kb/s; FLAC, del orden de la mitad.
    audio_kbps = {"pcm_s16le": 1536, "flac": 1000}.get(plan.settings.audio_codec or "", plan.settings.audio_bitrate_kbps)
    total_kbps = video_kbps + (audio_kbps if plan.has_audio else 0)
    return int(seconds * total_kbps * 1000 / 8)


def check_space(plan: RenderPlan, directory: Path, free: FreeBytes = _free) -> int:
    """Rechaza la exportación si no hay espacio. Devuelve el tamaño estimado."""
    estimated = estimate_bytes(plan)
    available = free(directory)
    if available < estimated + SPACE_MARGIN:
        raise VeditError(
            "render.no_space",
            f"No hay espacio suficiente para exportar: se necesitan unos {(estimated + SPACE_MARGIN) / 2**30:.1f} GB "
            f"y quedan {available / 2**30:.1f} GB libres en la unidad de exportación.",
        )
    return estimated


def unique_path(directory: Path, name: str, ext: str = ".mp4") -> Path:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .") or "exportacion"
    path = directory / f"{stem}{ext}"
    n = 2
    while path.exists():
        path = directory / f"{stem} ({n}){ext}"
        n += 1
    return path


def _has_alpha(video: dict) -> bool:
    """ProRes 4444 declara un formato de píxel con alfa; VP9 lleva el alfa aparte y lo marca con la etiqueta alpha_mode."""
    tags = {k.lower(): v for k, v in (video.get("tags") or {}).items()}
    return (video.get("pix_fmt") or "").startswith("yuva") or tags.get("alpha_mode") == "1"


def verify_output(path: Path, plan: RenderPlan, decode: str = "all") -> dict:
    """Comprueba el archivo exportado: duración, dimensiones, fps, pistas y que se decodifica sin errores.

    `decode`: «all» (todo el archivo), «audio» (solo el audio: el video de una exportación por segmentos se comprobó trozo a
    trozo al crearlo) o «none»."""
    problems: list[str] = []
    probe = ffmpeg.run(
        [ffmpeg.find_ffmpeg().ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
        timeout=60,
    )
    if probe.returncode != 0:
        raise VeditError("render.verify_failed", "El archivo exportado no se puede leer.", probe.stderr.strip()[-200:])
    data = json.loads(probe.stdout)
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"), None)
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    expected_s = plan.duration_flicks / tb.FLICKS_PER_SECOND
    duration = float(data["format"].get("duration") or 0)
    gif = plan.settings.container == "gif"
    # El GIF guarda los tiempos en centésimas de segundo: su duración y su cadencia no son exactas.
    tolerance = float(1 / plan.fps) + AAC_FRAME_S + (0.1 if gif else 0)
    if abs(duration - expected_s) > tolerance:
        problems.append(f"Duración {duration:.3f} s; se esperaban {expected_s:.3f} s.")

    if not plan.has_video:
        if video is not None and video.get("disposition", {}).get("attached_pic") != 1:
            problems.append("Hay una pista de video inesperada.")
    elif video is None:
        problems.append("Falta la pista de video.")
    else:
        if (video["width"], video["height"]) != (plan.width, plan.height):
            problems.append(f"Dimensiones {video['width']}×{video['height']}; se esperaban {plan.width}×{plan.height}.")
        n, d = video["avg_frame_rate"].split("/")
        if not gif and d != "0" and abs(Fraction(int(n), int(d)) - plan.fps) > Fraction(1, 100):
            problems.append(f"Fotogramas por segundo {n}/{d}; se esperaban {plan.fps}.")
        expected_codec = CODEC_NAMES[plan.settings.encoder]
        if plan.settings.alpha and not _has_alpha(video):
            problems.append("Se pidió transparencia y el archivo no la lleva.")
        if video["codec_name"] != expected_codec:
            problems.append(f"Códec de video {video['codec_name']}; se esperaba {expected_codec}.")
    if plan.has_audio and audio is None:
        problems.append("Falta la pista de audio.")
    if not plan.has_audio and audio is not None:
        problems.append("Hay una pista de audio inesperada.")
    if audio is not None and (audio["channels"], int(audio["sample_rate"])) != (
        plan.settings.audio_channels,
        plan.output_sample_rate,
    ):
        problems.append(f"Audio {audio['channels']} canales a {audio['sample_rate']} Hz.")
    expected_audio = AUDIO_CODEC_NAMES.get(plan.settings.audio_codec or "")
    if audio is not None and expected_audio and audio["codec_name"] != expected_audio:
        problems.append(f"Códec de audio {audio['codec_name']}; se esperaba {expected_audio}.")
    subs = [s for s in streams if s["codec_type"] == "subtitle"]
    if plan.subtitle_track and not subs:
        problems.append("Falta la pista de subtítulos seleccionable.")
    if not plan.subtitle_track and subs:
        problems.append("Hay una pista de subtítulos inesperada.")

    if decode != "none":
        only = ["-vn", "-sn"] if decode == "audio" else []
        run = ffmpeg.run(
            [ffmpeg.find_ffmpeg().ffmpeg, "-v", "error", "-i", path, *only, "-f", "null", "-"], timeout=600
        )
        if run.returncode != 0 or run.stderr.strip():
            problems.append(
                "Errores al decodificar el archivo: " + (run.stderr.strip().splitlines() or ["sin detalle"])[0][:160]
            )

    return {
        "ok": not problems,
        "problems": problems,
        "size_bytes": path.stat().st_size,
        "duration_s": round(duration, 3),
        "expected_duration_s": round(expected_s, 3),
        "video": video
        and {
            "codec": video["codec_name"],
            "width": video["width"],
            "height": video["height"],
            "fps": video["avg_frame_rate"],
            "pix_fmt": video.get("pix_fmt"),
            "alpha": _has_alpha(video),
        },
        "audio": audio
        and {"codec": audio["codec_name"], "channels": audio["channels"], "sample_rate": int(audio["sample_rate"])},
        "subtitles": [{"codec": s["codec_name"], "language": (s.get("tags") or {}).get("language")} for s in subs],
    }


def run_export(
    plan: RenderPlan,
    exports_dir: Path,
    temp_dir: Path,
    name: str,
    progress: Progress = lambda _f: None,
    on_process: OnProcess = lambda _p: None,
    free: FreeBytes = _free,
    scene_cache: Path | None = None,
    scene_runner=None,
) -> dict:
    """Exporta y verifica. Escribe en `<nombre>.partial` dentro de la carpeta de destino y lo renombra al
    terminar: nunca queda un archivo a medias con el nombre final. Cancelar o fallar borra el parcial."""
    exports_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)
    estimated = check_space(plan, exports_dir, free)
    final = unique_path(exports_dir, name, container_spec(plan.settings.container)["ext"])
    partial = final.with_name(final.name + ".partial")

    temp_files: list[Path] = []

    def temp_file(suffix: str, prefix: str, content: str) -> Path:
        fd, name_ = tempfile.mkstemp(suffix=suffix, prefix=prefix, dir=temp_dir)
        p = Path(name_)
        temp_files.append(p)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        return p

    written: list[Path] = []
    try:
        ass_path = temp_file(".ass", "subs-", plan.ass_text) if plan.ass_text else None
        srt_path = temp_file(".srt", "subs-", plan.srt_text) if plan.subtitle_track and plan.srt_text else None
        chapters_path = temp_file(".txt", "chapters-", plan.chapters_text) if plan.chapters_text else None
        aux_paths: list[Path] = []
        for data in plan.aux_files:  # curvas de volumen de los keyframes
            fd, name_ = tempfile.mkstemp(suffix=".f32", prefix="env-", dir=temp_dir)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            temp_files.append(Path(name_))
            aux_paths.append(Path(name_))
        lut_paths: list[Path] = []
        for text in plan.lut_files:  # tablas 3D del color de los clips
            lut_paths.append(temp_file(".cube", "lut-", text))
        mask_paths: list[Path] = []
        for data in plan.mask_files:  # máscaras de forma de los clips (imágenes PGM)
            fd, name_ = tempfile.mkstemp(suffix=".pgm", prefix="mask-", dir=temp_dir)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            temp_files.append(Path(name_))
            mask_paths.append(Path(name_))
        scene_dirs: list[Path] = []
        base_progress = progress
        if plan.scene_jobs:  # gráficos: Electron dibuja los fotogramas antes de codificar (primer 10 %)
            progress(0.0)
            cache = scene_cache or (temp_dir / "scenes")
            kwargs = {"runner": scene_runner} if scene_runner else {}
            for i, job in enumerate(plan.scene_jobs):
                scene_dirs.append(render_frames(job, cache, **kwargs))
                progress(0.1 * (i + 1) / len(plan.scene_jobs))
            progress = lambda f: base_progress(0.1 + 0.9 * f)  # noqa: E731
        run_plan = plan.with_aux(aux_paths, mask_paths, scene_dirs) if (aux_paths or mask_paths or scene_dirs) else plan
        measured: dict | None = None
        loudnorm_filter = ""
        encode_progress = progress
        if plan.settings.loudness_lufs is not None and plan.has_audio:
            progress(0.0)
            measured = loudness.measure_pass(run_plan, temp_dir, on_process)
            loudnorm_filter = loudness.second_pass_filter(measured, plan) or ""
            encode_progress = lambda f: progress(0.05 + 0.95 * f)  # noqa: E731  (la medición ocupa el primer 5 %)
        script = temp_file(".txt", "filter-", plan.filter_script(ass_path, loudnorm_filter, lut_paths))
        ffmpeg.run_with_progress(
            run_plan.ffmpeg_args(script, partial, srt_path, chapters_path), plan.duration_flicks, encode_progress, on_process
        )
        report = verify_output(partial, plan)
        if plan.settings.loudness_lufs is not None and plan.has_audio:
            report["loudness"] = loudness.check_result(partial, plan, measured)
        if not report["ok"]:
            raise VeditError(
                "render.verify_failed", "El archivo exportado no pasó la verificación.", " ".join(report["problems"])
            )
        os.replace(partial, final)
        # Archivos de subtítulos independientes, con el mismo nombre que el video.
        for ext, text in plan.sidecars.items():
            side = final.with_suffix(f".{ext}")
            side.write_text(text, encoding="utf-8")
            written.append(side)
    finally:
        for p in temp_files:
            p.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
    report["path"] = str(final)
    report["estimated_bytes"] = estimated
    report["sidecars"] = [str(p) for p in written]
    return report
