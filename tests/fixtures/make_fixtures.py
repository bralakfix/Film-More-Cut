"""Genera medios de prueba pequeños con FFmpeg (lavfi). Nada de esto se versiona.

Cada fixture tiene propiedades conocidas que las pruebas comparan con el resultado del análisis.
Uso directo:  python tests/fixtures/make_fixtures.py
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from vedit_engine.media.ffmpeg import find_ffmpeg

OUT = Path(__file__).resolve().parent / "generated"


@dataclass(frozen=True)
class Fixture:
    name: str
    kind: str
    args: list[str]
    width: int | None = None
    height: int | None = None
    fps: str | None = None
    duration_s: float | None = None
    channels: int | None = None
    sample_rate: int | None = None
    needs_proxy: bool = False


_V = "testsrc2=size={w}x{h}:rate={r}"
_A = "sine=frequency=440:sample_rate={sr}"

FIXTURES = [
    Fixture(
        "clip_h264.mp4",
        "video",
        [
            "-f",
            "lavfi",
            "-i",
            _V.format(w=320, h=240, r="30000/1001"),
            "-f",
            "lavfi",
            "-i",
            _A.format(sr=48000),
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-shortest",
        ],
        320,
        240,
        "30000/1001",
        2.0,
        2,
        48000,
        False,
    ),
    Fixture(
        "clip_mov.mov",
        "video",
        [
            "-f",
            "lavfi",
            "-i",
            _V.format(w=256, h=144, r=25),
            "-f",
            "lavfi",
            "-i",
            _A.format(sr=44100),
            "-t",
            "1.5",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ac",
            "1",
            "-shortest",
        ],
        256,
        144,
        "25/1",
        1.5,
        1,
        44100,
        False,
    ),
    Fixture(
        "clip_mkv.mkv",
        "video",
        [
            "-f",
            "lavfi",
            "-i",
            _V.format(w=320, h=180, r=24),
            "-f",
            "lavfi",
            "-i",
            _A.format(sr=48000),
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "libopus",
            "-ac",
            "2",
            "-shortest",
        ],
        320,
        180,
        "24/1",
        2.0,
        2,
        48000,
        True,
    ),
    Fixture(
        "clip_hevc_10bit.mp4",
        "video",
        [
            "-f",
            "lavfi",
            "-i",
            _V.format(w=320, h=240, r=30),
            "-t",
            "1",
            "-c:v",
            "libx265",
            "-pix_fmt",
            "yuv420p10le",
            "-x265-params",
            "log-level=error",
        ],
        320,
        240,
        "30/1",
        1.0,
        None,
        None,
        True,
    ),
    Fixture(
        "tone.wav",
        "audio",
        ["-f", "lavfi", "-i", _A.format(sr=48000), "-t", "1", "-ac", "2", "-c:a", "pcm_s16le"],
        duration_s=1.0,
        channels=2,
        sample_rate=48000,
    ),
    Fixture(
        "tone.mp3",
        "audio",
        ["-f", "lavfi", "-i", _A.format(sr=44100), "-t", "1", "-c:a", "libmp3lame", "-b:a", "128k"],
        duration_s=1.0,
        channels=1,
        sample_rate=44100,
    ),
    Fixture(
        "tone.m4a",
        "audio",
        ["-f", "lavfi", "-i", _A.format(sr=48000), "-t", "1", "-c:a", "aac"],
        duration_s=1.0,
        channels=1,
        sample_rate=48000,
    ),
    Fixture(
        "frame.png",
        "image",
        ["-f", "lavfi", "-i", _V.format(w=640, h=360, r=1), "-frames:v", "1"],
        640,
        360,
    ),
    # Destello blanco de 100 ms y pitido de 1 kHz de 50 ms al inicio de cada segundo: sirve para medir
    # la sincronía de audio y video del montaje exportado.
    Fixture(
        "sync.mp4",
        "video",
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=320x240:r=30,drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='lt(mod(t,1),0.1)'",
            # aevalsrc evalúa por muestra: el pitido empieza exactamente en cada segundo
            # (volume con enable solo conmuta en fronteras de bloques de 1024 muestras).
            "-f",
            "lavfi",
            "-i",
            "aevalsrc=0.25*sin(2*PI*1000*t)*lt(mod(t\\,1)\\,0.05):sample_rate=48000",
            "-t",
            "8",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ac",
            "1",
        ],
        320,
        240,
        "30/1",
        8.0,
        1,
        48000,
        False,
    ),
    Fixture(
        "long_720p.mp4",
        "video",
        [
            "-f",
            "lavfi",
            "-i",
            _V.format(w=1280, h=720, r=30),
            "-f",
            "lavfi",
            "-i",
            _A.format(sr=48000),
            "-t",
            "20",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
        ],
        1280,
        720,
        "30/1",
        20.0,
        1,
        48000,
        False,
    ),
]


def build(out: Path = OUT, force: bool = False) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_ffmpeg().ffmpeg
    paths: dict[str, Path] = {}
    for fx in FIXTURES:
        path = out / fx.name
        if force or not path.exists():
            subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", *fx.args, str(path)], check=True)
        paths[fx.name] = path

    # Archivos inválidos para probar errores comprensibles.
    corrupt = out / "corrupt.mp4"
    if force or not corrupt.exists():
        corrupt.write_bytes(os.urandom(4096))
    empty = out / "empty.mov"
    empty.write_bytes(b"")
    text = out / "notes.txt"
    text.write_text("esto no es un video\n", encoding="utf-8")
    paths.update({"corrupt.mp4": corrupt, "empty.mov": empty, "notes.txt": text})
    return paths


if __name__ == "__main__":
    for name, p in build(force=True).items():
        print(f"{name}: {p.stat().st_size} bytes")
