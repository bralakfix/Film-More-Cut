"""Ayudantes de las pruebas de la Fase 6: videos de color sólido, lectura de fotogramas exportados y exportación rápida."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from timeline_helpers import make_doc

from vedit_core.errors import VeditError
from vedit_core.paths import get_paths
from vedit_engine.graphics.export import electron_command
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export

ROOT = get_paths().root


def ff() -> str:
    return str(ffmpeg.find_ffmpeg().ffmpeg)


def solid_video(path: Path, color: str, w: int = 320, h: int = 240, dur: float = 3, fps: int = 30, audio: bool = False):
    if path.exists():
        return path
    a = ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-c:a", "aac", "-shortest"] if audio else []
    subprocess.run(
        [ff(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s={w}x{h}:r={fps}:d={dur}", *a,
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-t", str(dur), str(path)],
        check=True,
    )  # fmt: skip
    return path


def pattern_video(path: Path, w: int = 640, h: int = 360, dur: float = 4, fps: int = 30):
    """Video de barras de color con detalle (para medir zoom, enfoque y desenfoque)."""
    if not path.exists():
        subprocess.run(
            [ff(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r={fps}:d={dur}",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "12", str(path)],
            check=True,
        )  # fmt: skip
    return path


def frame_rgb(path: Path, t: float, w: int | None = None, h: int | None = None) -> np.ndarray:
    """Fotograma del video exportado como matriz (alto, ancho, 3) de RGB; con `w`×`h`, reducido a ese tamaño."""
    info = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffprobe), "-v", "error", "-select_streams", "v", "-show_entries",
         "stream=width,height", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip().split(",")  # fmt: skip
    iw, ih = int(info[0]), int(info[1])
    vf = ["format=rgb24"]
    if w and h:
        vf = [f"scale={w}:{h}:flags=area", "format=rgb24"]
        iw, ih = w, h
    raw = subprocess.run(
        [ff(), "-v", "error", "-ss", f"{t}", "-i", str(path), "-frames:v", "1", "-vf", ",".join(vf), "-f", "rawvideo", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, dtype=np.uint8).reshape(ih, iw, 3)


def png_rgba(path: Path) -> np.ndarray:
    """PNG decodificado como RGBA (alto, ancho, 4)."""
    info = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffprobe), "-v", "error", "-select_streams", "v", "-show_entries",
         "stream=width,height", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip().split(",")  # fmt: skip
    raw = subprocess.run(
        [ff(), "-v", "error", "-i", str(path), "-vf", "format=rgba", "-f", "rawvideo", "-"],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(int(info[1]), int(info[0]), 4)


def settings(w: int = 640, h: int = 360, **kw) -> ExportSettings:
    base = {"width": w, "height": h, "fps": None, "encoder": "libx264", "quality": "low", "fit": "contain"}
    return ExportSettings(**{**base, **kw})


def export(doc: dict, tmp: Path, name: str = "out", catalog=None, **kw) -> tuple[Path, dict, object]:
    plan = build_plan(doc, settings(**kw), catalog=catalog)
    report = run_export(plan, tmp / "exports", tmp / "tmp", name, scene_cache=tmp / "scenes")
    assert report["ok"], report["problems"]
    return Path(report["path"]), report, plan


def project(tmp: Path, files: dict[str, Path]) -> tuple[dict, dict[str, str]]:
    return make_doc(files, list(files))


def mean_abs(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(a.astype(int) - b.astype(int)).mean())


def ensure_renderer() -> None:
    """Compila el renderizador de gráficos (Electron + paquete de la escena) si falta; omite la prueba si no es posible."""
    try:
        electron_command()
        return
    except VeditError:
        pass
    npm = shutil.which("npm") or str(ROOT / "tools" / "node" / "npm.cmd")
    for args in (["-w", "app/desktop", "run", "build"], ["-w", "app/ui", "run", "build:scene"]):
        subprocess.run([npm, *args], cwd=ROOT, capture_output=True, check=False, shell=False)
    try:
        electron_command()
    except VeditError as exc:
        pytest.skip(f"El renderizador de gráficos no está disponible: {exc.user_message}")
