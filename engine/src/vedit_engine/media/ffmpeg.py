"""Localización de FFmpeg y detección real de sus capacidades (encoders, filtros, aceleración)."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from vedit_core.errors import VeditError
from vedit_core.paths import get_paths

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


@dataclass(frozen=True)
class FfmpegTools:
    ffmpeg: Path
    ffprobe: Path


def find_ffmpeg() -> FfmpegTools:
    """Prefiere el FFmpeg portátil de tools\\; si no existe, el del PATH."""
    exe = ".exe" if sys.platform == "win32" else ""
    bundled = get_paths().tools / "ffmpeg" / "bin"
    candidates = [(bundled / f"ffmpeg{exe}", bundled / f"ffprobe{exe}")]
    on_path = (shutil.which("ffmpeg"), shutil.which("ffprobe"))
    if all(on_path):
        candidates.append((Path(on_path[0]), Path(on_path[1])))
    for ffmpeg, ffprobe in candidates:
        if ffmpeg.is_file() and ffprobe.is_file():
            return FfmpegTools(ffmpeg, ffprobe)
    raise VeditError(
        "ffmpeg.not_found",
        "No se encontró FFmpeg. Ejecuta scripts\\setup.ps1 para instalarlo en tools\\.",
    )


def run(args: list[str | Path], timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(a) for a in args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_NO_WINDOW,
    )


def run_with_progress(
    args: list,
    duration_flicks: int | None,
    progress: Callable[[float], None],
    on_process: Callable[[subprocess.Popen], None],
) -> None:
    """Ejecuta FFmpeg informando del avance (-progress → out_time_us). `on_process` recibe el proceso para
    que la cola pueda matarlo al cancelar. Lanza VeditError("ffmpeg.failed") si termina con error."""
    cmd = [
        str(find_ffmpeg().ffmpeg),
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostats",
        "-y",
        "-progress",
        "pipe:1",
        *map(str, args),
    ]
    total_us = (duration_flicks / 705_600_000 * 1e6) if duration_flicks else None
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True, creationflags=_NO_WINDOW)
        on_process(proc)
        assert proc.stdout is not None
        for line in proc.stdout:
            if total_us and line.startswith("out_time_us="):
                value = line.split("=", 1)[1].strip()
                if value.isdigit():
                    progress(min(0.99, int(value) / total_us))
        code = proc.wait()
        if code != 0:
            err.seek(0)
            lines = err.read().decode("utf-8", "replace").strip().splitlines()
            # La última línea suele ser una consecuencia («Nothing was written…»); la causa es la primera que lo dice.
            cause = next((ln for ln in lines if "Error while" in ln or "failed:" in ln), None)
            raise VeditError(
                "ffmpeg.failed", "FFmpeg no pudo procesar el archivo.", cause or (lines[-1] if lines else f"código {code}")
            )
    progress(1.0)


@lru_cache(maxsize=1)
def version() -> str:
    out = run([find_ffmpeg().ffmpeg, "-hide_banner", "-version"]).stdout
    match = re.match(r"ffmpeg version (\S+)", out)
    return match.group(1) if match else "desconocida"


def _list(kind: str) -> set[str]:
    out = run([find_ffmpeg().ffmpeg, "-hide_banner", f"-{kind}"]).stdout
    names: set[str] = set()
    for line in out.splitlines():
        # Formato: " V....D libx264   descripción"  /  " TS afftdn  A->A  descripción"
        parts = line.split()
        if len(parts) >= 2 and re.fullmatch(r"[A-Z.|]{2,6}", parts[0]):
            names.add(parts[1])
    return names


@lru_cache(maxsize=1)
def encoders() -> frozenset[str]:
    return frozenset(_list("encoders"))


@lru_cache(maxsize=1)
def filters() -> frozenset[str]:
    return frozenset(_list("filters"))


@lru_cache(maxsize=1)
def hwaccels() -> frozenset[str]:
    out = run([find_ffmpeg().ffmpeg, "-hide_banner", "-hwaccels"]).stdout
    return frozenset(line.strip() for line in out.splitlines()[1:] if line.strip())


def probe_encoder(
    name: str, timeout: float = 30, audio: bool = False, seconds: float = 1.0, extra: list[str] | None = None
) -> tuple[bool, str]:
    """Codifica unos instantes de vídeo (o de audio estéreo a 48 kHz) sintético para comprobar que el encoder funciona de
    verdad (p. ej. NVENC puede estar compilado pero no disponible en la GPU o el driver)."""
    source = "sine=frequency=440:sample_rate=48000" if audio else "testsrc2=size=320x240:rate=30"
    stream = ["-ac", "2", "-c:a", name] if audio else ["-c:v", name, *(extra or [])]
    result = run(
        [find_ffmpeg().ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", source, "-t", f"{seconds:g}",
         *stream, "-f", "null", "-"],
        timeout=timeout,
    )  # fmt: skip
    if result.returncode == 0:
        return True, ""
    lines = result.stderr.strip().splitlines()
    return False, lines[-1] if lines else f"código {result.returncode}"
