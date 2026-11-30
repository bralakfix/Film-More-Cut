"""Pruebas de las vistas previas WebP animadas de `plugins/builtin/` (Tarea A14)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from vedit_core.paths import get_paths
from vedit_engine.media import ffmpeg as media_ffmpeg

ROOT = get_paths().root
BUILTIN_DIR = ROOT / "plugins" / "builtin"
MAX_BYTES = 150 * 1024
MAX_DURATION_MS = 2000


@dataclass(frozen=True)
class AnimatedWebPInfo:
    width: int
    height: int
    has_anim_flag: bool
    has_anim_chunk: bool
    frame_durations_ms: list[int]
    vp8_frames: list[bytes]

    @property
    def total_duration_ms(self) -> int:
        return sum(self.frame_durations_ms)


def parse_animated_webp(data: bytes) -> AnimatedWebPInfo:
    """Analiza un archivo RIFF/WEBP animado según RFC 9649."""
    assert len(data) >= 12, "Archivo WebP demasiado corto"
    assert data[:4] == b"RIFF", "Falta cabecera RIFF"
    assert data[8:12] == b"WEBP", "Falta firma WEBP"
    riff_size = struct.unpack_from("<I", data, 4)[0]
    assert riff_size + 8 == len(data), "Tamaño RIFF inconsistente"

    pos = 12
    width = height = 0
    has_anim_flag = False
    has_anim_chunk = False
    durations: list[int] = []
    vp8_frames: list[bytes] = []

    while pos + 8 <= len(data):
        fourcc = data[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", data, pos + 4)[0]
        payload = data[pos + 8 : pos + 8 + chunk_size]
        assert len(payload) == chunk_size, f"Chunk {fourcc!r} truncado"
        pos += 8 + chunk_size + (chunk_size & 1)

        if fourcc == b"VP8X":
            assert chunk_size == 10
            has_anim_flag = bool(payload[0] & 0x02)
            width = int.from_bytes(payload[4:7], "little") + 1
            height = int.from_bytes(payload[7:10], "little") + 1
        elif fourcc == b"ANIM":
            assert chunk_size == 6
            has_anim_chunk = True
        elif fourcc == b"ANMF":
            assert chunk_size >= 24
            dur = int.from_bytes(payload[12:15], "little")
            durations.append(dur)
            sub_fourcc = payload[16:20]
            sub_size = struct.unpack_from("<I", payload, 20)[0]
            assert sub_fourcc in (b"VP8 ", b"VP8L")
            vp8_frames.append(payload[24 : 24 + sub_size])

    return AnimatedWebPInfo(
        width=width,
        height=height,
        has_anim_flag=has_anim_flag,
        has_anim_chunk=has_anim_chunk,
        frame_durations_ms=durations,
        vp8_frames=vp8_frames,
    )


def _load_make_previews():
    script = ROOT / "scripts" / "make_previews.py"
    spec = importlib.util.spec_from_file_location("make_previews", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["make_previews"] = mod
    spec.loader.exec_module(mod)
    return mod


def _plugin_dirs() -> list[Path]:
    return sorted(p for p in BUILTIN_DIR.iterdir() if p.is_dir() and (p / "plugin.json").is_file())


def test_every_builtin_plugin_has_valid_animated_webp_preview():
    """Cada plugin incluido tiene un `preview.webp` animado 160x90, <= 2 s y <= 150 kB."""
    dirs = _plugin_dirs()
    assert len(dirs) >= 60

    for plugin_dir in dirs:
        preview = plugin_dir / "preview.webp"
        assert preview.is_file(), f"Falta preview.webp en {plugin_dir.name}"
        raw = preview.read_bytes()
        assert len(raw) <= MAX_BYTES, f"{plugin_dir.name}: {len(raw)} bytes > {MAX_BYTES}"

        info = parse_animated_webp(raw)
        assert (info.width, info.height) == (160, 90), plugin_dir.name
        assert info.has_anim_flag and info.has_anim_chunk, plugin_dir.name
        assert len(info.vp8_frames) >= 2, plugin_dir.name
        assert 0 < info.total_duration_ms <= MAX_DURATION_MS, plugin_dir.name


def test_representative_preview_frames_decode_with_ffmpeg(tmp_path: Path):
    """Extrae fotogramas VP8 de una muestra de efecto, transición y gráfico y los decodifica con FFmpeg."""
    ffmpeg_bin = media_ffmpeg.find_ffmpeg().ffmpeg
    samples = [
        BUILTIN_DIR / "builtin.effect.blur" / "preview.webp",
        BUILTIN_DIR / "builtin.effect.chroma-key" / "preview.webp",
        BUILTIN_DIR / "builtin.transition.crossfade" / "preview.webp",
        BUILTIN_DIR / "builtin.graphics.title" / "preview.webp",
    ]
    for sample in samples:
        info = parse_animated_webp(sample.read_bytes())
        for idx in (0, len(info.vp8_frames) // 2, len(info.vp8_frames) - 1):
            vp8 = info.vp8_frames[idx]
            pad = b"\x00" if len(vp8) & 1 else b""
            body = b"WEBP" + b"VP8 " + struct.pack("<I", len(vp8)) + vp8 + pad
            single = tmp_path / f"{sample.parent.name}_{idx}.webp"
            single.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)

            proc = subprocess.run(
                [str(ffmpeg_bin), "-v", "error", "-i", str(single), "-f", "null", "-"],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, f"{sample.parent.name} frame {idx}: {proc.stderr}"
            assert proc.stderr == ""


def test_make_previews_is_deterministic_for_effect_and_transition(tmp_path: Path):
    """Repetir la generación para el mismo plugin produce exactamente los mismos bytes (SHA-256)."""
    mod = _load_make_previews()
    for plugin_name in ("builtin.effect.blur", "builtin.transition.crossfade"):
        plugin_dir = BUILTIN_DIR / plugin_name
        out_a = tmp_path / "a" / f"{plugin_name}.webp"
        out_b = tmp_path / "b" / f"{plugin_name}.webp"

        res_a = mod.generate_plugin_preview(plugin_dir, out_a)
        res_b = mod.generate_plugin_preview(plugin_dir, out_b)
        assert res_a.skipped_reason is None and res_b.skipped_reason is None
        sha_a = hashlib.sha256(out_a.read_bytes()).hexdigest()
        sha_b = hashlib.sha256(out_b.read_bytes()).hexdigest()
        assert sha_a == sha_b

        manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
        assert manifest["id"] == plugin_name
