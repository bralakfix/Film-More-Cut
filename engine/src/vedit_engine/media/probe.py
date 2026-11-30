"""Análisis de medios con ffprobe: metadatos normalizados, huella y compatibilidad con el visor."""

from __future__ import annotations

import hashlib
import json
from fractions import Fraction
from pathlib import Path

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from . import ffmpeg

IMAGE_FORMATS = {"image2", "png_pipe", "jpeg_pipe", "webp_pipe", "bmp_pipe", "tiff_pipe", "gif", "svg_pipe"}
# Lo que Chromium (Electron) reproduce sin proxy.
BROWSER_VIDEO_CODECS = {"h264", "vp8", "vp9", "av1"}
BROWSER_AUDIO_CODECS = {"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le", "pcm_f32le", "pcm_u8"}
BROWSER_CONTAINERS = ("mp4", "mov", "webm", "wav", "mp3", "ogg", "flac", "m4a")
MAX_PREVIEW_HEIGHT = 1080
_FINGERPRINT_CHUNK = 1 << 20


def fingerprint(path: Path) -> str:
    """Huella rápida: tamaño + fecha + hash del primer y último MiB. Cambia si el archivo cambia."""
    st = path.stat()
    h = hashlib.sha256(f"{st.st_size}:{st.st_mtime_ns}".encode())
    with path.open("rb") as f:
        h.update(f.read(_FINGERPRINT_CHUNK))
        if st.st_size > 2 * _FINGERPRINT_CHUNK:
            f.seek(-_FINGERPRINT_CHUNK, 2)
            h.update(f.read())
    return h.hexdigest()[:32]


def _rate(text: str | None) -> Fraction | None:
    if not text or text in ("0/0", "0"):
        return None
    try:
        rate = tb.parse_rate(text)
    except (ValueError, ZeroDivisionError):
        return None
    return rate if 0 < rate < 1000 else None


def _rotation(stream: dict) -> int:
    for side in stream.get("side_data_list", []):
        if "rotation" in side:
            return int(round(float(side["rotation"]))) % 360
    tag = stream.get("tags", {}).get("rotate")
    return int(tag) % 360 if tag else 0


def _duration(fmt: dict, streams: list[dict]) -> int | None:
    for value in [fmt.get("duration"), *(s.get("duration") for s in streams)]:
        if value not in (None, "N/A"):
            return tb.seconds_to_flicks(Fraction(value))
    return None


def probe(path: str | Path) -> dict:
    """Devuelve metadatos normalizados. Lanza VeditError con un mensaje comprensible si no se puede leer."""
    path = Path(path)
    if not path.is_file():
        raise VeditError("media.not_found", f"No existe el archivo: {path.name}", str(path))
    if path.stat().st_size == 0:
        raise VeditError("media.empty", f"El archivo está vacío: {path.name}", str(path))

    result = ffmpeg.run(
        [ffmpeg.find_ffmpeg().ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
        timeout=60,
    )
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else f"código {result.returncode}"
        raise VeditError(
            "media.unreadable",
            f"No se pudo leer «{path.name}»: el archivo está dañado o su formato no es compatible.",
            detail,
        )
    data = json.loads(result.stdout or "{}")
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    video = [s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    if not video and not audio:
        raise VeditError("media.no_streams", f"«{path.name}» no contiene video ni audio.", fmt.get("format_name"))

    format_name = fmt.get("format_name", "")
    is_image = bool(video) and not audio and (format_name in IMAGE_FORMATS or format_name.endswith("_pipe"))
    kind = "image" if is_image else ("video" if video else "audio")

    info: dict = {
        "kind": kind,
        "container": format_name,
        "size_bytes": int(fmt.get("size") or path.stat().st_size),
        "duration": None if is_image else _duration(fmt, streams),
        "bit_rate": int(fmt["bit_rate"]) if fmt.get("bit_rate") else None,
        "video": None,
        "audio": None,
    }
    if video:
        v = video[0]
        rate = _rate(v.get("avg_frame_rate")) or _rate(v.get("r_frame_rate"))
        info["video"] = {
            "codec": v.get("codec_name"),
            "profile": v.get("profile"),
            "width": v.get("width"),
            "height": v.get("height"),
            "pix_fmt": v.get("pix_fmt"),
            "fps": {"num": rate.numerator, "den": rate.denominator} if rate and not is_image else None,
            "rotation": _rotation(v),
            "color_transfer": v.get("color_transfer"),
            "color_primaries": v.get("color_primaries"),
            "color_space": v.get("color_space"),
            "color_range": v.get("color_range"),
            "field_order": v.get("field_order"),
        }
    camera = _camera(fmt, video[0] if video else None)
    if camera:
        info["camera"] = camera
    blob = " ".join(
        str(v) for v in {**(fmt.get("tags") or {}), **((video[0] if video else {}).get("tags") or {})}.values()
    )
    if blob.strip():
        info["tags_blob"] = blob[:400]
    if audio:
        a = audio[0]
        info["audio"] = {
            "codec": a.get("codec_name"),
            "channels": a.get("channels"),
            "channel_layout": a.get("channel_layout"),
            "sample_rate": int(a["sample_rate"]) if a.get("sample_rate") else None,
            "streams": len(audio),
        }
    if info["duration"] is None and not is_image:
        raise VeditError("media.no_duration", f"No se pudo determinar la duración de «{path.name}».")

    info["needs_proxy"], info["proxy_reason"] = _needs_proxy(info, path)
    return info


def _camera(fmt: dict, stream: dict | None) -> dict | None:
    """Marca y modelo de la cámara si el contenedor los declara (etiquetas habituales de MOV/MP4)."""
    tags = {**(fmt.get("tags") or {}), **((stream or {}).get("tags") or {})}
    low = {k.lower(): str(v) for k, v in tags.items()}
    make = next((v for k, v in low.items() if k.endswith(("make", "manufacturer"))), None)
    model = next((v for k, v in low.items() if k.endswith("model")), None)
    return {"make": make, "model": model} if make or model else None


def _needs_proxy(info: dict, path: Path) -> tuple[bool, str | None]:
    if info["kind"] == "image":
        return False, None
    container_ok = any(c in info["container"].split(",") for c in BROWSER_CONTAINERS) or path.suffix.lower() in (
        ".mp4",
        ".mov",
        ".m4a",
        ".webm",
        ".wav",
        ".mp3",
        ".ogg",
        ".flac",
    )
    if path.suffix.lower() in (".mkv", ".avi", ".mts", ".m2ts", ".wmv", ".flv"):
        container_ok = False
    if not container_ok:
        return True, f"contenedor {info['container']} no reproducible en el visor"
    a = info["audio"]
    if a and a["codec"] not in BROWSER_AUDIO_CODECS:
        return True, f"audio {a['codec']} no reproducible en el visor"
    v = info["video"]
    if v:
        if v["codec"] not in BROWSER_VIDEO_CODECS:
            return True, f"códec de video {v['codec']} no reproducible en el visor"
        if v["pix_fmt"] not in ("yuv420p", "yuvj420p"):
            return True, f"formato de píxel {v['pix_fmt']} no reproducible en el visor"
        if (v["height"] or 0) > MAX_PREVIEW_HEIGHT:
            return True, f"resolución {v['width']}x{v['height']}: proxy para edición fluida"
    return False, None
