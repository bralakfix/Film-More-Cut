"""Mide el rendimiento real de exportación en este equipo (alimenta docs/RENDIMIENTO.md).

Uso:  .\\.venv\\Scripts\\python.exe scripts\\bench_export.py
Exporta el clip de 20 s (720p) a distintas resoluciones y codificadores y muestra los fotogramas por segundo
de codificación, la relación con el tiempo real y el tamaño del archivo. No toca proyectos ni exportaciones.
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
sys.path.insert(0, str(ROOT / "tests" / "python"))

import make_fixtures  # noqa: E402
from timeline_helpers import edit, make_doc  # noqa: E402

from vedit_engine.media import ffmpeg  # noqa: E402
from vedit_engine.render import ExportSettings, build_plan, run_export  # noqa: E402

CASES = [
    ("1080p", 1920, 1080, "libx264", "medium"),
    ("1080p", 1920, 1080, "libx264", "high"),
    ("1080p", 1920, 1080, "libx265", "medium"),
    ("1080p", 1920, 1080, "h264_nvenc", "high"),
    ("1080p", 1920, 1080, "hevc_nvenc", "high"),
    ("2160p", 3840, 2160, "libx264", "medium"),
    ("2160p", 3840, 2160, "h264_nvenc", "medium"),
]


def main() -> None:
    media = make_fixtures.build()
    doc, ids = make_doc(media, ["long_720p.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["long_720p.mp4"], start=0)
    seconds, fps = 20, 30
    print(f"FFmpeg {ffmpeg.version()} · clip de {seconds} s a {fps} fps (720p → destino)\n")
    print(
        f"{'resolución':<11}{'codificador':<13}{'calidad':<9}{'tiempo':>8}{'fps cod.':>10}{'× tiempo real':>15}{'tamaño':>10}"
    )
    with tempfile.TemporaryDirectory(dir=ROOT / "temp") as tmp:
        for label, w, h, enc, quality in CASES:
            ok, why = ffmpeg.probe_encoder(enc) if enc.endswith("nvenc") else (True, "")
            if not ok:
                print(f"{label:<11}{enc:<13}{quality:<9}  no disponible: {why}")
                continue
            plan = build_plan(doc, ExportSettings(w, h, None, enc, quality, "contain"))
            t0 = time.perf_counter()
            report = run_export(plan, Path(tmp) / "exports", Path(tmp) / "temp", f"{label}-{enc}-{quality}")
            elapsed = time.perf_counter() - t0
            frames = seconds * fps
            print(
                f"{label:<11}{enc:<13}{quality:<9}{elapsed:>7.1f}s{frames / elapsed:>10.1f}{seconds / elapsed:>14.2f}×"
                f"{report['size_bytes'] / 2**20:>8.1f} MB  {'' if report['ok'] else '¡verificación fallida!'}"
            )


if __name__ == "__main__":
    main()
