"""Perfiles de exportación (config/export-profiles) y ajustes efectivos de una exportación."""

from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path

from vedit_core.errors import VeditError
from vedit_core.schemas import validate

# Codificadores por GPU (ADR-0017): NVIDIA NVENC, Intel Quick Sync (QSV) y AMD AMF. Solo se ofrecen si la prueba de
# codificación del arranque funciona en este equipo; si fallan al exportar, se repite por CPU (CPU_FALLBACK).
HW_ENCODERS = ("h264_nvenc", "hevc_nvenc", "h264_qsv", "hevc_qsv", "h264_amf", "hevc_amf")
ENCODERS = ("libx264", "libx265", *HW_ENCODERS)  # los que se eligen en MP4, MOV y MKV
ENCODER_LABELS = {
    "libx264": "H.264 (CPU) · mejor calidad por tamaño",
    "libx265": "H.265 (CPU) · archivos más pequeños, lento",
    "h264_nvenc": "H.264 (GPU NVIDIA) · rápido",
    "hevc_nvenc": "H.265 (GPU NVIDIA) · rápido, archivos pequeños",
    "h264_qsv": "H.264 (GPU Intel Quick Sync) · rápido",
    "hevc_qsv": "H.265 (GPU Intel Quick Sync) · rápido, archivos pequeños",
    "h264_amf": "H.264 (GPU AMD) · rápido",
    "hevc_amf": "H.265 (GPU AMD) · rápido, archivos pequeños",
    "libvpx-vp9": "VP9 (CPU)",
    "gif": "GIF (paleta de 256 colores)",
    "prores_ks": "ProRes 422 (CPU) · para seguir editando, archivos muy grandes",
    "dnxhd": "DNxHR (CPU) · para seguir editando, archivos muy grandes",
    "cfhd": "CineForm (CPU) · para seguir editando, archivos grandes",
    "ffv1": "FFV1 sin pérdida (interno: clips compuestos)",
}
# Intermedios (exportación E4): para seguir editando en otro programa. Calidad constante por perfil del códec; no usan
# tasa de bits fija. La calidad del editor se traduce a su escala: ProRes LT/422/HQ, DNxHR LB/SQ/HQ y CineForm.
INTERMEDIATES = ("prores_ks", "dnxhd", "cfhd")
PRORES_PROFILE = {"high": 3, "medium": 2, "low": 1}  # 3 = 422 HQ, 2 = 422, 1 = 422 LT
DNXHR_PROFILE = {"high": "dnxhr_hq", "medium": "dnxhr_sq", "low": "dnxhr_lb"}
CFHD_QUALITY = {"high": "film3", "medium": "film1", "low": "high"}
# Transparencia (E4): solo ProRes 4444 (MOV) y VP9 con alfa (WebM). Lo que no cubre ningún clip queda transparente.
ALPHA_CODECS = ("prores_ks", "libvpx-vp9")
AUDIO_RATES = (44100, 48000)
AUDIO_BITRATES = (64, 96, 128, 160, 192, 256, 320)
# Códec que queda en el archivo con cada codificador (lo que comprueba ffprobe).
CODEC_NAMES = {"libx264": "h264", "h264_nvenc": "h264", "libx265": "hevc", "hevc_nvenc": "hevc", "libvpx-vp9": "vp9",
               "h264_qsv": "h264", "hevc_qsv": "hevc", "h264_amf": "h264", "hevc_amf": "hevc",
               "gif": "gif", "prores_ks": "prores", "dnxhd": "dnxhd", "cfhd": "cfhd", "ffv1": "ffv1"}  # fmt: skip
# Si la GPU falla al codificar, se repite con el codificador por CPU del mismo códec.
CPU_FALLBACK = {enc: "libx264" if enc.startswith("h264") else "libx265" for enc in HW_ENCODERS}
# CRF de x264 por nivel de calidad. x265 usa +3 (equivalente visual); NVENC usa cq propio; VP9 (WebM), su escala.
CRF = {"high": 18, "medium": 21, "low": 25}
NVENC_CQ = {"high": 20, "medium": 24, "low": 28}
# Quick Sync: calidad constante (ICQ, -global_quality). AMF: QP constante (CQP), que admite cualquier Radeon con AMF
# (QVBR solo los controladores recientes). Misma escala que NVENC. La prueba del arranque usa estos mismos ajustes.
QSV_QUALITY = NVENC_CQ
AMF_QP = NVENC_CQ
VP9_CRF = {"high": 30, "medium": 34, "low": 38}

# Matriz de formatos de salida (exportación E2): tipo (video, gif o audio), extensión, muxer de FFmpeg, codificadores de
# vídeo admitidos (el primero es el de por defecto; vacío = sin imagen), códec de audio, códec de la pista de subtítulos
# seleccionable (None = no admite) y si guarda capítulos. La ventana se dibuja con esta tabla y los ajustes se validan con
# ella: no se puede pedir una combinación que el formato no admite.
CONTAINERS: dict[str, dict] = {
    "mp4": {"label": "MP4 (H.264/H.265)", "kind": "video", "ext": ".mp4", "format": "mp4", "codecs": ENCODERS,
            "audio": "aac", "subs": "mov_text", "chapters": True},
    "mov": {"label": "MOV (QuickTime: H.264/H.265, ProRes, DNxHR, CineForm)", "kind": "video", "ext": ".mov",
            "format": "mov", "codecs": ENCODERS + INTERMEDIATES,
            "audio": "aac", "subs": "mov_text", "chapters": True},
    "mkv": {"label": "MKV (Matroska, H.264/H.265)", "kind": "video", "ext": ".mkv", "format": "matroska",
            "codecs": ENCODERS, "audio": "aac", "subs": "srt", "chapters": True},
    "webm": {"label": "WebM (VP9 + Opus, por CPU)", "kind": "video", "ext": ".webm", "format": "webm",
             "codecs": ("libvpx-vp9",), "audio": "libopus", "subs": "webvtt", "chapters": False},
    "gif": {"label": "GIF animado (sin sonido)", "kind": "gif", "ext": ".gif", "format": "gif", "codecs": ("gif",),
            "audio": None, "subs": None, "chapters": False},
    "wav": {"label": "WAV (solo audio, sin pérdida)", "kind": "audio", "ext": ".wav", "format": "wav", "codecs": (),
            "audio": "pcm_s16le", "subs": None, "chapters": False},
    "flac": {"label": "FLAC (solo audio, sin pérdida comprimido)", "kind": "audio", "ext": ".flac", "format": "flac",
             "codecs": (), "audio": "flac", "subs": None, "chapters": False},
    "mp3": {"label": "MP3 (solo audio)", "kind": "audio", "ext": ".mp3", "format": "mp3", "codecs": (),
            "audio": "libmp3lame", "subs": None, "chapters": False},
    "m4a": {"label": "M4A (solo audio, AAC)", "kind": "audio", "ext": ".m4a", "format": "ipod", "codecs": (),
            "audio": "aac", "subs": None, "chapters": False},
}  # fmt: skip
# Formato interno de los clips compuestos (render/nested.py): FFV1 sin pérdida con transparencia y audio PCM en MKV. No se
# ofrece en la ventana de exportar ni se puede pedir en un perfil.
NESTED_CONTAINER = {"label": "Intermedio de clip compuesto", "kind": "video", "ext": ".mkv", "format": "matroska",
                    "codecs": ("ffv1",), "audio": "pcm_s16le", "subs": None, "chapters": False}  # fmt: skip
AUDIO_CODEC_NAMES = {"aac": "aac", "libopus": "opus", "pcm_s16le": "pcm_s16le", "flac": "flac", "libmp3lame": "mp3"}
ALL_CODECS = tuple(dict.fromkeys(c for spec in CONTAINERS.values() for c in spec["codecs"]))
INTERNAL_CONTAINERS = {"nested": NESTED_CONTAINER}


def container_spec(name: str) -> dict:
    """Descripción de un formato de salida, incluidos los internos."""
    return CONTAINERS.get(name) or INTERNAL_CONTAINERS[name]
AUDIO_ENCODERS = tuple(dict.fromkeys(spec["audio"] for spec in CONTAINERS.values() if spec["audio"]))

# Resolución y fps propios: lados pares entre 16 y 7680 px (8K; los mismos límites que al crear un proyecto) y de 1 a
# 120 fps. El H.264 por NVENC no pasa de 4096 px por lado (límite de NVENC en H.264, documentado por NVIDIA; H.265 por
# NVENC llega a 8192).
MIN_SIDE, MAX_SIDE = 16, 7680
NVENC_H264_MAX_SIDE = 4096
MIN_FPS, MAX_FPS = 1, 120


def check_size(width: object, height: object, encoder: str | None = None) -> None:
    """Rechaza dimensiones que FFmpeg o el codificador no aceptan (impares, fuera de rango)."""
    for side in (width, height):
        if isinstance(side, bool) or not isinstance(side, int) or not MIN_SIDE <= side <= MAX_SIDE:
            raise VeditError("export.bad_size", f"El ancho y el alto deben estar entre {MIN_SIDE} y {MAX_SIDE} px.")
        if side % 2:
            raise VeditError("export.bad_size", "El ancho y el alto deben ser pares (lo exige el formato de color 4:2:0).")
    h264_gpu = encoder in HW_ENCODERS and encoder.startswith("h264")
    if h264_gpu and max(width, height) > NVENC_H264_MAX_SIDE:  # type: ignore[call-overload]
        raise VeditError(
            "export.bad_size",
            f"H.264 por GPU no pasa de {NVENC_H264_MAX_SIDE} px por lado: usa H.265 o el codificador por CPU.",
        )


@dataclass(frozen=True)
class ExportSettings:
    """Ajustes efectivos de una exportación: el perfil más lo que el usuario cambia."""

    width: int
    height: int
    fps: Fraction | None  # None = fps del proyecto
    encoder: str
    quality: str
    fit: str
    bitrate_kbps: int | None = None
    audio_bitrate_kbps: int = 192
    profile_id: str | None = None
    # Subtítulos: "none", "burn" (grabados en la imagen) o "track" (pista seleccionable mov_text en MP4).
    subtitles: str = "none"
    # Archivos independientes que se guardan junto al video: subconjunto de ("srt", "vtt", "ass").
    sidecars: tuple[str, ...] = ()
    # Normalización de sonoridad (EBU R128) en dos pasadas: objetivo en LUFS integrados (None = sin normalizar),
    # pico real máximo (dBTP) y rango de sonoridad objetivo (LU).
    loudness_lufs: float | None = None
    true_peak_db: float = -1.0
    loudness_lra: float = 11.0
    # Exportación por segmentos con caché: «auto» (montajes largos con cortes seguros), «on» (siempre que se pueda) u «off».
    segments: str = "auto"
    # Formato de salida (ver CONTAINERS): vídeo (mp4, mov, mkv, webm), gif o solo audio (wav, flac, mp3, m4a).
    container: str = "mp4"
    # Capítulos desde los marcadores de la línea de tiempo (MP4, MOV y MKV).
    chapters: bool = False
    # Audio de salida (E4): frecuencia (None = la del proyecto; Opus siempre 48 kHz) y canales (1 = mono, 2 = estéreo).
    audio_rate: int | None = None
    audio_channels: int = 2
    # Transparencia (E4): lo que no cubre ningún clip queda transparente (solo ProRes 4444 y VP9).
    alpha: bool = False

    def __post_init__(self) -> None:
        # El codificador es siempre uno del formato: WebM lleva VP9, el GIF el suyo y el solo audio ninguno («»). Así no
        # se reserva la GPU para un MP3 ni se espera H.264 en un WebM aunque el perfil diga otra cosa.
        codecs = container_spec(self.container)["codecs"]
        if self.encoder not in codecs:
            object.__setattr__(self, "encoder", codecs[0] if codecs else "")

    @property
    def container_kind(self) -> str:
        return container_spec(self.container)["kind"]

    @property
    def audio_codec(self) -> str | None:
        return container_spec(self.container)["audio"]

    @classmethod
    def from_profile(cls, profile: dict, **overrides) -> ExportSettings:
        fps = profile.get("fps")
        base = cls(
            width=profile["width"],
            height=profile["height"],
            fps=Fraction(fps["num"], fps["den"]) if fps else None,
            encoder=profile["encoder"],
            quality=profile["quality"],
            fit=profile["fit"],
            bitrate_kbps=profile.get("bitrate_kbps"),
            audio_bitrate_kbps=profile.get("audio_bitrate_kbps", 192),
            profile_id=profile["id"],
            loudness_lufs=profile.get("loudness_lufs"),
            container=profile.get("container", "mp4"),
            audio_rate=profile.get("audio_rate"),
            audio_channels=profile.get("audio_channels", 2),
            alpha=bool(profile.get("alpha", False)),
        )
        clean = {k: v for k, v in overrides.items() if v is not None}
        if "encoder" in clean and clean["encoder"] not in ALL_CODECS:
            raise VeditError("export.bad_encoder", f"Codificador no válido: {clean['encoder']}")
        if "quality" in clean and clean["quality"] not in CRF:
            raise VeditError("export.bad_quality", "La calidad debe ser alta, media o baja.")
        if "fit" in clean and clean["fit"] not in ("contain", "cover"):
            raise VeditError("export.bad_fit", "El ajuste debe ser «contain» o «cover».")
        if "subtitles" in clean and clean["subtitles"] not in ("none", "burn", "track"):
            raise VeditError("export.bad_subtitles", "Los subtítulos deben ser «none», «burn» o «track».")
        if "sidecars" in clean:
            bad = set(clean["sidecars"]) - {"srt", "vtt", "ass"}
            if bad:
                raise VeditError("export.bad_subtitles", f"Formato de subtítulos no válido: {', '.join(sorted(bad))}.")
            clean["sidecars"] = tuple(dict.fromkeys(clean["sidecars"]))
        if "segments" in clean and clean["segments"] not in ("auto", "on", "off"):
            raise VeditError("export.bad_segments", "La exportación por segmentos debe ser «auto», «on» u «off».")
        if "container" in clean and clean["container"] not in CONTAINERS:
            raise VeditError("export.bad_container", f"Formato de salida no válido: {clean['container']}.")
        spec = CONTAINERS[clean.get("container", "mp4")]
        kind = spec["kind"]
        if clean.get("subtitles") == "track" and (kind != "video" or not spec["subs"]):
            raise VeditError(
                "export.bad_subtitles", "Una pista de subtítulos seleccionable necesita un formato de vídeo con sonido."
            )
        if kind == "audio" and clean.get("subtitles") == "burn":
            raise VeditError("export.bad_subtitles", "Una exportación de solo audio no puede llevar subtítulos grabados.")
        if clean.get("chapters") and not spec["chapters"]:
            raise VeditError("export.bad_chapters", "Los capítulos solo se guardan en MP4, MOV y MKV.")
        # El codificador pedido debe ser uno de los del formato (WebM es VP9; el GIF, el suyo). El del perfil, si el formato
        # no lo admite, se cambia por el del formato (ver __post_init__).
        if "encoder" in clean and spec["codecs"] and clean["encoder"] not in spec["codecs"]:
            raise VeditError(
                "export.bad_combination",
                f"{spec['label']} no admite {ENCODER_LABELS[clean['encoder']].split(' · ')[0]}.",
            )
        if "loudness_lufs" in clean and not -40 <= clean["loudness_lufs"] <= -5:
            raise VeditError("export.bad_loudness", "La sonoridad objetivo debe estar entre -40 y -5 LUFS.")
        if "true_peak_db" in clean and not -9 <= clean["true_peak_db"] <= 0:
            raise VeditError("export.bad_loudness", "El pico real máximo debe estar entre -9 y 0 dBTP.")
        if isinstance(clean.get("fps"), dict):
            fps = clean["fps"]
            if not (isinstance(fps.get("num"), int) and isinstance(fps.get("den"), int) and fps["den"] > 0):
                raise VeditError("export.bad_fps", "Los fotogramas por segundo deben ser una fracción entera.")
            clean["fps"] = Fraction(fps["num"], fps["den"])
        if "fps" in clean and not MIN_FPS <= clean["fps"] <= MAX_FPS:
            raise VeditError("export.bad_fps", f"Los fotogramas por segundo deben estar entre {MIN_FPS} y {MAX_FPS}.")
        if "audio_rate" in clean and clean["audio_rate"] not in AUDIO_RATES:
            raise VeditError("export.bad_audio", "La frecuencia del audio debe ser 44 100 o 48 000 Hz.")
        if "audio_channels" in clean and clean["audio_channels"] not in (1, 2):
            raise VeditError("export.bad_audio", "El audio debe ser mono (1 canal) o estéreo (2).")
        if "audio_bitrate_kbps" in clean and clean["audio_bitrate_kbps"] not in AUDIO_BITRATES:
            raise VeditError("export.bad_audio", "La tasa del audio debe ser 64, 96, 128, 160, 192, 256 o 320 kb/s.")
        settings = replace(base, **clean)
        check_size(settings.width, settings.height, settings.encoder)
        if settings.audio_codec == "libopus" and settings.audio_rate == 44100:
            raise VeditError("export.bad_combination", "WebM lleva el audio en Opus, que solo admite 48 000 Hz.")
        if settings.encoder in INTERMEDIATES and settings.bitrate_kbps:
            raise VeditError(
                "export.bad_combination", "ProRes, DNxHR y CineForm no usan tasa de bits fija: elige una calidad."
            )
        if settings.alpha and settings.encoder not in ALPHA_CODECS:
            raise VeditError(
                "export.bad_combination", "La transparencia solo se guarda en ProRes 4444 (MOV) o en VP9 (WebM)."
            )
        return settings

    @classmethod
    def from_dict(cls, data: dict) -> ExportSettings:
        """Inversa de `to_dict` (los ajustes viajan como JSON dentro del trabajo de la cola)."""
        fps = data.get("fps")
        return cls(
            width=data["width"],
            height=data["height"],
            fps=Fraction(fps["num"], fps["den"]) if fps else None,
            encoder=data["encoder"],
            quality=data["quality"],
            fit=data["fit"],
            bitrate_kbps=data.get("bitrate_kbps"),
            audio_bitrate_kbps=data.get("audio_bitrate_kbps", 192),
            profile_id=data.get("profile_id"),
            subtitles=data.get("subtitles", "none"),
            sidecars=tuple(data.get("sidecars", ())),
            loudness_lufs=data.get("loudness_lufs"),
            true_peak_db=data.get("true_peak_db", -1.0),
            loudness_lra=data.get("loudness_lra", 11.0),
            segments=data.get("segments", "auto"),
            container=data.get("container", "mp4"),
            chapters=bool(data.get("chapters", False)),
            audio_rate=data.get("audio_rate"),
            audio_channels=data.get("audio_channels", 2),
            alpha=bool(data.get("alpha", False)),
        )

    def to_dict(self) -> dict:
        return {
            "width": self.width,
            "height": self.height,
            "fps": {"num": self.fps.numerator, "den": self.fps.denominator} if self.fps else None,
            "encoder": self.encoder,
            "quality": self.quality,
            "fit": self.fit,
            "bitrate_kbps": self.bitrate_kbps,
            "audio_bitrate_kbps": self.audio_bitrate_kbps,
            "profile_id": self.profile_id,
            "subtitles": self.subtitles,
            "sidecars": list(self.sidecars),
            "loudness_lufs": self.loudness_lufs,
            "true_peak_db": self.true_peak_db,
            "loudness_lra": self.loudness_lra,
            "segments": self.segments,
            "container": self.container,
            "chapters": self.chapters,
            "audio_rate": self.audio_rate,
            "audio_channels": self.audio_channels,
            "alpha": self.alpha,
        }


USER_PREFIX = "mio-"  # los perfiles del usuario nunca pueden tener el id de uno de fábrica
PROFILE_NAME_MAX = 60


def _read_profiles(directory: Path | None) -> list[dict]:
    if directory is None or not directory.is_dir():
        return []
    profiles = []
    for file in sorted(directory.glob("*.json")):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            validate("export-profile", data)
        except (ValueError, VeditError):
            continue  # un perfil inválido se omite: no tumba al resto
        profiles.append(data)
    return profiles


def load_profiles(directory: Path, user_dir: Path | None = None) -> list[dict]:
    """Los perfiles de fábrica (`config/export-profiles`) y, detrás, los del usuario (`user: true`), validados."""
    factory = _read_profiles(directory)
    user = [{**p, "user": True} for p in _read_profiles(user_dir) if p["id"].startswith(USER_PREFIX)]
    return factory + user


def get_profile(directory: Path, profile_id: str, user_dir: Path | None = None) -> dict:
    for p in load_profiles(directory, user_dir):
        if p["id"] == profile_id:
            return p
    raise VeditError("export.unknown_profile", f"No existe el perfil de exportación «{profile_id}».")


def _slug(name: str) -> str:
    ascii_ = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_).strip("-")[:40].strip("-") or "perfil"


def save_user_profile(user_dir: Path, name: str, settings: ExportSettings, description: str = "") -> dict:
    """«Guardar como perfil»: los ajustes efectivos (formato, códec, tamaño, fps, calidad, tasa de bits, sonoridad) con
    ese nombre. Lo propio de una exportación (tramo, carpeta, subtítulos, capítulos) no se guarda. Con el mismo nombre,
    se sustituye el perfil anterior del usuario."""
    name = name.strip()
    if not 1 <= len(name) <= PROFILE_NAME_MAX:
        raise VeditError("export.bad_profile_name", f"El nombre del perfil debe tener entre 1 y {PROFILE_NAME_MAX} caracteres.")
    profile = {
        "schema_version": 1,
        "id": USER_PREFIX + _slug(name),
        "name": name,
        "description": description.strip(),
        "width": settings.width,
        "height": settings.height,
        "fps": {"num": settings.fps.numerator, "den": settings.fps.denominator} if settings.fps else None,
        "encoder": settings.encoder or "libx264",  # solo audio no usa codificador de vídeo
        "quality": settings.quality,
        "bitrate_kbps": settings.bitrate_kbps,
        "fit": settings.fit,
        "audio_bitrate_kbps": settings.audio_bitrate_kbps,
        "loudness_lufs": settings.loudness_lufs,
        "container": settings.container,
        "audio_rate": settings.audio_rate,
        "audio_channels": settings.audio_channels,
        "alpha": settings.alpha,
    }
    validate("export-profile", profile)
    user_dir.mkdir(parents=True, exist_ok=True)
    target = user_dir / f"{profile['id']}.json"
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, target)
    return {**profile, "user": True}


def delete_user_profile(user_dir: Path, profile_id: str) -> None:
    """Borra un perfil del usuario; los de fábrica no se pueden borrar."""
    target = user_dir / f"{profile_id}.json"
    if not profile_id.startswith(USER_PREFIX) or not re.fullmatch(r"[a-z0-9-]+", profile_id) or not target.is_file():
        raise VeditError("export.unknown_profile", "Solo se pueden borrar los perfiles que guardaste tú.")
    target.unlink()


def encoder_args(settings: ExportSettings) -> list[str]:
    """Argumentos de vídeo de FFmpeg para el codificador y la calidad pedidos."""
    enc, q = settings.encoder, settings.quality
    kbps = settings.bitrate_kbps
    if settings.container == "gif":
        return ["-c:v", "gif"]  # la paleta se calcula en el grafo (palettegen/paletteuse)
    if settings.container == "nested":  # intermedio sin pérdida (solo fotogramas clave: se puede cortar en cualquiera)
        return ["-c:v", "ffv1", "-level", "3", "-slices", "12", "-slicecrc", "1", "-pix_fmt", "yuva420p",
                "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
    bt709 = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    if settings.container == "webm":
        # VP9 por CPU (la GTX 1080 no codifica VP9 ni AV1): calidad constante o tasa fija. Con alfa, yuva420p y sin
        # fotogramas de referencia alternativos (libvpx no los admite con transparencia).
        pix = ["-pix_fmt", "yuva420p", "-auto-alt-ref", "0"] if settings.alpha else ["-pix_fmt", "yuv420p"]
        args = ["-c:v", "libvpx-vp9", *pix, "-row-mt", "1", "-deadline", "good", "-cpu-used", "4"]
        args += ["-b:v", f"{kbps}k"] if kbps else ["-crf", str(VP9_CRF[q]), "-b:v", "0"]
        return args + bt709
    if enc == "prores_ks":
        if settings.alpha:  # 4444 con alfa de 16 bits
            return ["-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le", "-alpha_bits", "16",
                    "-vendor", "apl0", *bt709]  # fmt: skip
        return ["-c:v", "prores_ks", "-profile:v", str(PRORES_PROFILE[q]), "-pix_fmt", "yuv422p10le", "-vendor", "apl0",
                *bt709]  # fmt: skip
    if enc == "dnxhd":
        return ["-c:v", "dnxhd", "-profile:v", DNXHR_PROFILE[q], "-pix_fmt", "yuv422p", *bt709]
    if enc == "cfhd":
        return ["-c:v", "cfhd", "-quality", CFHD_QUALITY[q], "-pix_fmt", "yuv422p10le", *bt709]
    args = ["-c:v", enc, "-pix_fmt", "yuv420p"]
    if enc in ("libx264", "libx265"):
        args += ["-preset", "medium"]
        if kbps:
            args += ["-b:v", f"{kbps}k", "-maxrate", f"{round(kbps * 1.5)}k", "-bufsize", f"{kbps * 2}k"]
        else:
            args += ["-crf", str(CRF[q] + (3 if enc == "libx265" else 0))]
        if enc == "libx264":
            args += ["-profile:v", "high"]
        else:
            args += ["-tag:v", "hvc1", "-x265-params", "log-level=error"]
    elif enc.endswith("_qsv"):
        args = ["-c:v", enc, "-pix_fmt", "nv12", "-preset", "medium"]  # QSV no admite yuv420p
        if kbps:
            args += ["-b:v", f"{kbps}k", "-maxrate", f"{round(kbps * 1.5)}k", "-bufsize", f"{kbps * 2}k"]
        else:
            args += ["-global_quality", str(QSV_QUALITY[q])]
        args += ["-profile:v", "high"] if enc == "h264_qsv" else ["-profile:v", "main", "-tag:v", "hvc1"]
    elif enc.endswith("_amf"):
        args += ["-quality", "balanced"]
        if kbps:
            args += ["-rc", "vbr_peak", "-b:v", f"{kbps}k", "-maxrate", f"{round(kbps * 1.5)}k"]
        else:
            qp = str(AMF_QP[q])
            args += ["-rc", "cqp", "-qp_i", qp, "-qp_p", qp]
        args += ["-profile:v", "high"] if enc == "h264_amf" else ["-profile:v", "main", "-tag:v", "hvc1"]
    else:
        args += ["-preset", "p5", "-rc", "vbr"]
        if kbps:
            args += ["-b:v", f"{kbps}k", "-maxrate", f"{round(kbps * 1.5)}k"]
        else:
            args += ["-cq", str(NVENC_CQ[q]), "-b:v", "0"]
        args += ["-profile:v", "high"] if enc == "h264_nvenc" else ["-tag:v", "hvc1"]
    args += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    return args
