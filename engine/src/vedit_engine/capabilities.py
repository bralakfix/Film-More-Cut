"""Proveedores de capacidades del motor (FFmpeg, encoders, filtros, sistema)."""

from __future__ import annotations

from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor

from vedit_core.capabilities import Capability, CapabilityRegistry
from vedit_core.errors import VeditError

from . import system
from .media import ffmpeg

# Encoders que ofrece la matriz de formatos (render.profiles): todos se prueban codificando de verdad al arrancar, en
# paralelo (los de CPU con un instante; NVENC con 1 s, porque puede estar compilado y no funcionar en la GPU o el driver).
VIDEO_ENCODERS = {
    "libx264": ("H.264 (CPU, libx264)", "cpu", ["export.h264"]),
    "h264_nvenc": ("H.264 (GPU, NVENC)", "gpu", ["export.h264", "export.h264.hw"]),
    "libx265": ("H.265 (CPU, libx265)", "cpu", ["export.h265"]),
    "hevc_nvenc": ("H.265 (GPU, NVENC)", "gpu", ["export.h265", "export.h265.hw"]),
    "h264_qsv": ("H.264 (GPU Intel, Quick Sync)", "gpu", ["export.h264", "export.h264.hw"]),
    "hevc_qsv": ("H.265 (GPU Intel, Quick Sync)", "gpu", ["export.h265", "export.h265.hw"]),
    "h264_amf": ("H.264 (GPU AMD, AMF)", "gpu", ["export.h264", "export.h264.hw"]),
    "hevc_amf": ("H.265 (GPU AMD, AMF)", "gpu", ["export.h265", "export.h265.hw"]),
    "libvpx-vp9": ("VP9 (CPU, libvpx)", "cpu", ["export.vp9"]),
    "gif": ("GIF animado", "cpu", ["export.gif"]),
    "prores_ks": ("ProRes (CPU)", "cpu", ["export.prores", "export.alpha"]),
    "dnxhd": ("DNxHR (CPU)", "cpu", ["export.dnxhr"]),
    "cfhd": ("CineForm (CPU)", "cpu", ["export.cineform"]),
}
# Lo que un codificador necesita para codificar la prueba (DNxHD sin perfil DNxHR solo admite tamaños fijos). Quick Sync
# y AMF se prueban con el mismo control de calidad que usa la exportación (render.profiles): hay gráficas que codifican
# pero no admiten ese modo, y así no se ofrecen.
PROBE_ARGS = {
    "dnxhd": ["-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p"],
    **{enc: ["-pix_fmt", "nv12", "-preset", "medium", "-global_quality", "24"] for enc in ("h264_qsv", "hevc_qsv")},
    **{enc: ["-pix_fmt", "yuv420p", "-rc", "cqp", "-qp_i", "24", "-qp_p", "24"] for enc in ("h264_amf", "hevc_amf")},
}
# Por qué no funciona un codificador por GPU, en palabras del usuario (el error de FFmpeg va detrás).
HW_HINTS = {
    "_nvenc": "Necesita una gráfica NVIDIA compatible con NVENC y su controlador al día.",
    "_qsv": "Necesita un procesador Intel con gráfica integrada (Quick Sync) activa y su controlador al día.",
    "_amf": "Necesita una gráfica AMD Radeon y su controlador al día.",
}
AUDIO_ENCODERS = {
    "aac": ("AAC", ["export.aac"]),
    "libopus": ("Opus", ["export.opus"]),
    "pcm_s16le": ("PCM 16 bits (WAV)", ["export.wav"]),
    "flac": ("FLAC", ["export.flac"]),
    "libmp3lame": ("MP3 (LAME)", ["export.mp3"]),
}


def _probe_all(names: list[tuple[str, bool]]) -> dict[str, tuple[bool, str]]:
    def probe(item: tuple[str, bool]) -> tuple[bool, str]:
        name, audio = item
        seconds = 1.0 if name.endswith(tuple(HW_HINTS)) else 0.2
        return ffmpeg.probe_encoder(name, audio=audio, seconds=seconds, extra=PROBE_ARGS.get(name, []))

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="encoder-probe") as pool:
        return dict(zip((n for n, _ in names), pool.map(probe, names), strict=True))

FILTER_GROUPS = {
    "audio.filters": (
        "M11",
        "Filtros de audio",
        [
            "loudnorm",
            "ebur128",
            "afftdn",
            "arnndn",
            "sidechaincompress",
            "silencedetect",
            "equalizer",
            "acompressor",
            "alimiter",
            "afade",
            "amix",
        ],
    ),
    "color.filters": ("M12", "Filtros de color", ["eq", "colorbalance", "colortemperature", "curves", "lut3d"]),
    "effects.filters": (
        "M13",
        "Filtros de efectos",
        ["gblur", "unsharp", "pixelize", "hue", "hflip", "vflip", "negate", "colorchannelmixer", "alphamerge", "noise",
         "deflicker", "tmix", "hqdn3d", "vignette", "lenscorrection", "colorhold", "colortemperature"],  # fmt: skip
    ),
    "compose.filters": (
        "M04",
        "Composición y transiciones",
        ["overlay", "scale", "pad", "xfade", "trim", "atrim", "concat", "setpts", "chromakey"],
    ),
}


def ffmpeg_capabilities() -> Iterable[Capability]:
    try:
        tools = ffmpeg.find_ffmpeg()
    except VeditError as exc:
        yield Capability("ffmpeg", "M05", "FFmpeg", "missing_dependency", reason=exc.user_message)
        return

    yield Capability(
        "ffmpeg",
        "M05",
        "FFmpeg (lectura, análisis y render)",
        "available",
        provides=["media.probe", "media.decode", "render.encode"],
        version=ffmpeg.version(),
        details={"path": str(tools.ffmpeg), "hwaccels": sorted(ffmpeg.hwaccels())},
    )

    encs = ffmpeg.encoders()
    entries = [(n, title, device, provides) for n, (title, device, provides) in VIDEO_ENCODERS.items()]
    entries += [(n, title, "cpu", provides) for n, (title, provides) in AUDIO_ENCODERS.items()]
    probed = _probe_all([(n, n in AUDIO_ENCODERS) for n, *_ in entries if n in encs])
    for name, title, device, provides in entries:
        if name not in encs:
            yield Capability(
                f"encoder.{name}",
                "M18",
                title,
                "missing_dependency",
                provides=provides,
                requires=["ffmpeg"],
                device=device,
                reason="El build de FFmpeg no incluye este encoder.",
            )
            continue
        ok, err = probed[name]
        hint = next((h for suffix, h in HW_HINTS.items() if name.endswith(suffix)), None)
        reason = None if ok else (f"{hint} (prueba: {err})" if hint else f"Compilado pero no utilizable: {err}")
        status = "available" if ok else "disabled"
        yield Capability(
            f"encoder.{name}",
            "M18",
            title,
            status,
            provides=provides,
            requires=["ffmpeg"],
            device=device,
            reason=reason,
        )

    flt = ffmpeg.filters()
    has_libass = "subtitles" in flt and "ass" in flt
    yield Capability(
        "subtitles.burn_in",
        "M06",
        "Subtítulos integrados (libass)",
        "available" if has_libass else "missing_dependency",
        provides=["captions.burn_in", "captions.ass"],
        requires=["ffmpeg"],
        reason=None if has_libass else "FFmpeg sin libass.",
    )
    for cap_id, (module, title, needed) in FILTER_GROUPS.items():
        missing = [f for f in needed if f not in flt]
        yield Capability(
            cap_id,
            module,
            title,
            "available" if not missing else "degraded",
            provides=[f"filter.{f}" for f in needed if f in flt],
            requires=["ffmpeg"],
            reason=("Faltan filtros: " + ", ".join(missing)) if missing else None,
        )


def system_capabilities() -> Iterable[Capability]:
    info = system.system_info()
    gpus = info["gpus"]
    if gpus:
        gpu = gpus[0]
        yield Capability(
            "gpu.nvidia",
            "M20",
            f"GPU {gpu['name']}",
            "available",
            provides=["gpu.cuda_driver", "gpu.nvenc"],
            device="gpu",
            version=gpu["driver"],
            details=gpu,
        )
    else:
        yield Capability(
            "gpu.nvidia",
            "M20",
            "GPU NVIDIA",
            "missing_dependency",
            device="gpu",
            reason="No se detectó una GPU NVIDIA (se usará la CPU).",
        )
    storage = info["storage"]
    yield Capability(
        "storage.project",
        "M20",
        "Almacenamiento del proyecto",
        "degraded" if storage["low"] else "available",
        reason=f"Quedan {storage['free_gb']} GB libres; el mínimo recomendado es {system.LOW_DISK_GB} GB."
        if storage["low"]
        else None,
        details=storage,
    )


def register(registry: CapabilityRegistry) -> None:
    registry.register("system", "M20", system_capabilities)
    registry.register("ffmpeg", "M05", ffmpeg_capabilities)
