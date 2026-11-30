"""Genera vistas previas WebP animadas (160x90, <= 2 s, <= 150 kB) para los plugins de `plugins/builtin/`.

Cada vista previa usa únicamente entradas sintéticas (`testsrc2`, `smptehdbars`, `color`/`drawgrid`) y las plantillas
declarativas de los propios plugins, sin material de terceros ni modificación de ningún archivo existente de los plugins.
Como el FFmpeg incluido no compila `libwebp`, codifica fotogramas intra VP8 en IVF mediante `libvpx` y los empaqueta en
un contenedor WebP animado estándar (RFC 9649).

Uso:
  .\\.venv\\Scripts\\python.exe scripts\\make_previews.py
  .\\.venv\\Scripts\\python.exe scripts\\make_previews.py --plugin builtin.effect.blur
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from vedit_core.paths import get_paths
from vedit_core.timebase import FLICKS_PER_SECOND
from vedit_engine.graphics import export as gfx_export
from vedit_engine.graphics import template as gfx_template
from vedit_engine.media import ffmpeg as media_ffmpeg
from vedit_engine.plugins import templates as plugin_templates

ROOT = Path(__file__).resolve().parents[1]
BUILTIN_DIR = ROOT / "plugins" / "builtin"

PREVIEW_WIDTH = 160
PREVIEW_HEIGHT = 90
PREVIEW_FPS = 10
PREVIEW_FRAMES = 15  # 1,5 s exactos a 10 fps (<= 2 s)
FRAME_DURATION_MS = 100
MAX_PREVIEW_BYTES = 150 * 1024
SCENE_RENDER_WIDTH = 320
SCENE_RENDER_HEIGHT = 180


@dataclass(frozen=True)
class PreviewResult:
    plugin_id: str
    plugin_type: str
    out_path: Path | None
    size_bytes: int
    skipped_reason: str | None = None


def _u24_le(value: int) -> bytes:
    if not 0 <= value <= 0xFFFFFF:
        raise ValueError(f"Valor fuera de rango uint24: {value}")
    return struct.pack("<I", value)[:3]


def _chunk(fourcc: bytes, payload: bytes) -> bytes:
    pad = b"\x00" if len(payload) & 1 else b""
    return fourcc + struct.pack("<I", len(payload)) + payload + pad


def ivf_to_animated_webp(ivf_bytes: bytes, *, frame_ms: int = FRAME_DURATION_MS) -> bytes:
    """Empaqueta un flujo IVF de fotogramas VP8 en un archivo WebP animado (RFC 9649)."""
    if len(ivf_bytes) < 32 or ivf_bytes[:4] != b"DKIF":
        raise ValueError("Flujo IVF inválido: falta cabecera DKIF.")
    codec, width, height = struct.unpack_from("<4sHH", ivf_bytes, 8)
    if codec != b"VP80":
        raise ValueError(f"Códec IVF inesperado (se esperaba VP80): {codec!r}")

    frames: list[bytes] = []
    pos = 32
    while pos + 12 <= len(ivf_bytes):
        frame_size = struct.unpack_from("<I", ivf_bytes, pos)[0]
        pos += 12
        payload = ivf_bytes[pos : pos + frame_size]
        if len(payload) != frame_size:
            raise ValueError("Fotograma IVF truncado.")
        frames.append(payload)
        pos += frame_size

    if len(frames) < 2:
        raise ValueError(f"Se esperaban al menos 2 fotogramas VP8, se obtuvieron {len(frames)}.")

    # VP8X: bit 1 = Animation (0x02), sin alfa ni metadatos extra.
    vp8x = _chunk(
        b"VP8X",
        b"\x02\x00\x00\x00" + _u24_le(width - 1) + _u24_le(height - 1),
    )
    anim = _chunk(b"ANIM", b"\x00\x00\x00\xff\x00\x00")

    anmf_chunks: list[bytes] = []
    frame_header = (
        _u24_le(0)
        + _u24_le(0)
        + _u24_le(width - 1)
        + _u24_le(height - 1)
        + _u24_le(frame_ms)
        + b"\x02"  # sin mezcla alfa, conservar fondo
    )
    for payload in frames:
        vp8_chunk = _chunk(b"VP8 ", payload)
        anmf_chunks.append(_chunk(b"ANMF", frame_header + vp8_chunk))

    body = b"WEBP" + vp8x + anim + b"".join(anmf_chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _vp8_encode_args(out_ivf: Path, *, bitrate: str = "220k", crf: int = 30) -> list[str]:
    return [
        "-c:v",
        "libvpx",
        "-g",
        "1",
        "-keyint_min",
        "1",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        bitrate,
        "-crf",
        str(crf),
        "-cpu-used",
        "4",
        "-threads",
        "1",
        "-an",
        "-f",
        "ivf",
        str(out_ivf),
    ]


def _run_ffmpeg_to_webp(
    ffmpeg_bin: Path,
    input_args: list[str],
    *,
    filter_args: list[str],
    work_dir: Path,
    out_path: Path,
) -> bytes:
    """Ejecuta FFmpeg a IVF (reintentando con mayor compresión si supera 150 kB) y escribe el WebP animado."""
    ivf_path = work_dir / "preview.ivf"
    for bitrate, crf in (("220k", 30), ("140k", 36), ("90k", 42)):
        if ivf_path.exists():
            ivf_path.unlink()
        cmd = [
            str(ffmpeg_bin),
            "-v",
            "error",
            "-y",
            *input_args,
            *filter_args,
            *_vp8_encode_args(ivf_path, bitrate=bitrate, crf=crf),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg falló ({proc.returncode}): {proc.stderr.strip()}")
        webp_bytes = ivf_to_animated_webp(ivf_path.read_bytes())
        if len(webp_bytes) <= MAX_PREVIEW_BYTES:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(webp_bytes)
            return webp_bytes
    raise RuntimeError(f"La vista previa superó {MAX_PREVIEW_BYTES} bytes ({len(webp_bytes)} bytes).")


def _generate_effect_preview(ffmpeg_bin: Path, manifest: dict, work_dir: Path, out_path: Path) -> bytes:
    plugin_id = manifest["id"]
    schema = manifest.get("config_schema")
    template = manifest["entry"]["ffmpeg_filter"]
    values = plugin_templates.resolve_params(plugin_id, schema, None)
    rendered = plugin_templates.render_template(template, schema, values)

    if plugin_id == "builtin.effect.chroma-key":
        # Primer plano verde sintético con una insignia centrada para mostrar el recorte alfa sobre testsrc2.
        fg = (
            f"color=c=0x00FF00:s={PREVIEW_WIDTH}x{PREVIEW_HEIGHT}:r={PREVIEW_FPS}:d=1.5,"
            "drawbox=x=32:y=16:w=96:h=58:color=0x2DD4BF@1:t=fill,"
            "drawbox=x=46:y=26:w=68:h=38:color=0x1A1C20@1:t=fill,format=yuva420p"
        )
        fc = (
            f"[1:v]{rendered}[fg];"
            f"[0:v][fg]overlay=shortest=1,scale={PREVIEW_WIDTH}:{PREVIEW_HEIGHT},setsar=1,format=yuv420p"
        )
        return _run_ffmpeg_to_webp(
            ffmpeg_bin,
            [
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=size={PREVIEW_WIDTH}x{PREVIEW_HEIGHT}:rate={PREVIEW_FPS}:duration=1.5,setsar=1,format=yuva420p",
                "-f",
                "lavfi",
                "-i",
                fg,
            ],
            filter_args=["-filter_complex", fc],
            work_dir=work_dir,
            out_path=out_path,
        )

    vf = f"{rendered},scale={PREVIEW_WIDTH}:{PREVIEW_HEIGHT},setsar=1,format=yuv420p"
    return _run_ffmpeg_to_webp(
        ffmpeg_bin,
        [
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={PREVIEW_WIDTH}x{PREVIEW_HEIGHT}:rate={PREVIEW_FPS}:duration=1.5,setsar=1",
        ],
        filter_args=["-vf", vf],
        work_dir=work_dir,
        out_path=out_path,
    )


def _generate_transition_preview(ffmpeg_bin: Path, manifest: dict, work_dir: Path, out_path: Path) -> bytes:
    plugin_id = manifest["id"]
    schema = manifest.get("config_schema")
    template = manifest["entry"]["ffmpeg_filter"]
    values = plugin_templates.resolve_params(plugin_id, schema, None)
    rendered = plugin_templates.render_template(template, schema, values, extras={"duration": "0.8", "offset": "0.35"})
    if "offset=" not in rendered:
        rendered = f"{rendered}:offset=0.35"

    fc = f"[0:v][1:v]{rendered},scale={PREVIEW_WIDTH}:{PREVIEW_HEIGHT},setsar=1,format=yuv420p"
    return _run_ffmpeg_to_webp(
        ffmpeg_bin,
        [
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={PREVIEW_WIDTH}x{PREVIEW_HEIGHT}:rate={PREVIEW_FPS}:duration=1.15,setsar=1,format=yuv420p",
            "-f",
            "lavfi",
            "-i",
            f"smptehdbars=size={PREVIEW_WIDTH}x{PREVIEW_HEIGHT}:rate={PREVIEW_FPS}:duration=1.15,setsar=1,format=yuv420p",
        ],
        filter_args=["-filter_complex", fc],
        work_dir=work_dir,
        out_path=out_path,
    )


def _generate_graphics_preview(
    ffmpeg_bin: Path,
    manifest: dict,
    plugin_dir: Path,
    work_dir: Path,
    cache_dir: Path,
    out_path: Path,
) -> bytes:
    plugin_id = manifest["id"]
    raw_scene = json.loads((plugin_dir / manifest["entry"]["scene"]).read_text(encoding="utf-8"))
    dur_flicks = round(1.5 * FLICKS_PER_SECOND)
    scene = gfx_template.instantiate(
        raw_scene,
        manifest.get("config_schema"),
        None,
        aspect=PREVIEW_WIDTH / PREVIEW_HEIGHT,
        duration=dur_flicks,
        plugin_id=plugin_id,
    )
    times = [round(k * FLICKS_PER_SECOND / PREVIEW_FPS) for k in range(PREVIEW_FRAMES)]
    assets = gfx_export.resolve_assets(scene, {})
    job = gfx_export.SceneJob(
        scene=scene,
        width=SCENE_RENDER_WIDTH,
        height=SCENE_RENDER_HEIGHT,
        times=times,
        assets=assets,
    )
    frames_dir = gfx_export.render_frames(job, cache_dir)
    bg = (
        f"color=c=0x161920:s={SCENE_RENDER_WIDTH}x{SCENE_RENDER_HEIGHT}:r={PREVIEW_FPS}:d=1.5,"
        "drawgrid=width=32:height=32:thickness=1:color=0x262B36@0.6,format=rgba"
    )
    fc = (
        "[0:v][1:v]overlay=shortest=1,"
        f"scale={PREVIEW_WIDTH}:{PREVIEW_HEIGHT}:flags=area,setsar=1,format=yuv420p"
    )
    return _run_ffmpeg_to_webp(
        ffmpeg_bin,
        [
            "-f",
            "lavfi",
            "-i",
            bg,
            "-framerate",
            str(PREVIEW_FPS),
            "-i",
            str(frames_dir / gfx_export.FRAME_PATTERN),
        ],
        filter_args=["-filter_complex", fc],
        work_dir=work_dir,
        out_path=out_path,
    )


def generate_plugin_preview(
    plugin_dir: Path,
    out_path: Path | None = None,
    *,
    cache_dir: Path | None = None,
) -> PreviewResult:
    """Genera el archivo `preview.webp` de un plugin individual y devuelve su resumen."""
    manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    plugin_id = manifest["id"]
    plugin_type = manifest["type"]
    target = out_path or (plugin_dir / "preview.webp")

    ffmpeg_bin = media_ffmpeg.find_ffmpeg().ffmpeg
    temp_root = get_paths().root / "temp"
    temp_root.mkdir(parents=True, exist_ok=True)
    own_cache = cache_dir is None
    scene_cache = cache_dir or (temp_root / "preview-scene-cache")
    scene_cache.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="mkprev-", dir=str(temp_root)) as tmp:
        work_dir = Path(tmp)
        try:
            if plugin_type == "effect":
                data = _generate_effect_preview(ffmpeg_bin, manifest, work_dir, target)
            elif plugin_type == "transition":
                data = _generate_transition_preview(ffmpeg_bin, manifest, work_dir, target)
            elif plugin_type == "graphics_template":
                data = _generate_graphics_preview(ffmpeg_bin, manifest, plugin_dir, work_dir, scene_cache, target)
            else:
                return PreviewResult(plugin_id, plugin_type, None, 0, f"Tipo de plugin no soportado: {plugin_type}")
            return PreviewResult(plugin_id, plugin_type, target, len(data), None)
        except Exception as exc:
            return PreviewResult(plugin_id, plugin_type, None, 0, str(exc))
        finally:
            if own_cache and scene_cache.exists():
                shutil.rmtree(scene_cache, ignore_errors=True)


def generate_all(
    builtin_dir: Path = BUILTIN_DIR,
    *,
    only: set[str] | None = None,
    out_root: Path | None = None,
) -> list[PreviewResult]:
    """Genera las vistas previas de todos los plugins en `builtin_dir` (o los indicados en `only`)."""
    temp_root = get_paths().root / "temp"
    temp_root.mkdir(parents=True, exist_ok=True)
    cache_dir = Path(tempfile.mkdtemp(prefix="preview-scenes-", dir=str(temp_root)))
    results: list[PreviewResult] = []
    try:
        for plugin_dir in sorted(p for p in builtin_dir.iterdir() if p.is_dir() and (p / "plugin.json").is_file()):
            manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
            pid = manifest["id"]
            if only and pid not in only:
                continue
            target = (out_root / pid / "preview.webp") if out_root else (plugin_dir / "preview.webp")
            res = generate_plugin_preview(plugin_dir, target, cache_dir=cache_dir)
            results.append(res)
    finally:
        shutil.rmtree(cache_dir, ignore_errors=True)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Genera vistas previas WebP animadas de plugins integrados.")
    parser.add_argument("--plugin", action="append", dest="plugins", help="ID concreto de plugin (repetible).")
    parser.add_argument("--out-dir", type=Path, help="Carpeta alternativa de salida (para pruebas).")
    args = parser.parse_args(argv)

    os.environ.setdefault("VEDIT_ROOT", str(ROOT))
    results = generate_all(
        only=set(args.plugins) if args.plugins else None,
        out_root=args.out_dir,
    )
    ok = [r for r in results if r.skipped_reason is None]
    skipped = [r for r in results if r.skipped_reason is not None]
    print(f"Vistas previas generadas: {len(ok)} / {len(results)}")
    if skipped:
        print("Omitidas / con error:")
        for r in skipped:
            print(f"  - {r.plugin_id} ({r.plugin_type}): {r.skipped_reason}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
