"""Normalización de sonoridad en dos pasadas (EBU R128) para la exportación.

Pasada 1: se mezcla solo el audio del montaje y se mide con `loudnorm` (sonoridad integrada, rango, pico real, umbral).
Pasada 2: la exportación aplica `loudnorm` en modo lineal con esos valores medidos (una ganancia constante más un
limitador de pico real), de modo que la sonoridad final cae en el objetivo sin comprimir la dinámica.
Después se vuelve a medir el archivo exportado y se informa de lo conseguido.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from vedit_core.errors import VeditError

from ..audio import analysis
from ..media import ffmpeg
from .plan import RenderPlan

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
SILENCE_LUFS = -60.0  # por debajo, el montaje se considera silencio y no se normaliza
TOLERANCE_LU = 1.0


def measure_pass(plan: RenderPlan, temp_dir: Path, on_process: Callable[[subprocess.Popen], None]) -> dict:
    """Primera pasada: mide la mezcla de audio del montaje. Devuelve el JSON de `loudnorm` (valores como texto)."""
    fd, name = tempfile.mkstemp(suffix=".txt", prefix="loudness-", dir=temp_dir)
    script = Path(name)
    try:
        with open(fd, "w", encoding="utf-8") as f:
            f.write(plan.measure_script())
        cmd = [str(ffmpeg.find_ffmpeg().ffmpeg), "-hide_banner", "-nostats", "-y", *plan.measure_args(script)]
        proc = subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            creationflags=_NO_WINDOW,
        )  # fmt: skip
        on_process(proc)
        _, err = proc.communicate()
        if proc.returncode != 0:
            raise VeditError("render.loudness_failed", "No se pudo medir la sonoridad del montaje.", err.strip()[-300:])
        return analysis.parse_loudnorm_json(err)
    finally:
        script.unlink(missing_ok=True)


def second_pass_filter(measured: dict, plan: RenderPlan) -> str | None:
    """Filtro `loudnorm` de la segunda pasada, o None si el montaje es (casi) silencio y no hay nada que normalizar."""
    s = plan.settings
    try:
        i = float(measured["input_i"])
    except (KeyError, ValueError):
        return None
    if i <= SILENCE_LUFS:
        return None
    return (
        f"loudnorm=I={s.loudness_lufs:g}:TP={s.true_peak_db:g}:LRA={s.loudness_lra:g}"
        f":measured_I={measured['input_i']}:measured_LRA={measured['input_lra']}"
        f":measured_TP={measured['input_tp']}:measured_thresh={measured['input_thresh']}"
        f":offset={measured['target_offset']}:linear=true,aresample={plan.sample_rate}"
    )


def check_result(path: Path, plan: RenderPlan, measured: dict | None) -> dict:
    """Mide el archivo exportado y compara con el objetivo."""
    target = plan.settings.loudness_lufs
    out = analysis.measure_loudness(path)
    achieved = out["integrated_lufs"]
    report = {
        "target_lufs": target,
        "true_peak_limit_dbtp": plan.settings.true_peak_db,
        "achieved_lufs": achieved,
        "true_peak_dbtp": out["true_peak_dbtp"],
        "lra": out["lra"],
        "input_lufs": float(measured["input_i"]) if measured and "input_i" in measured else None,
        "normalized": measured is not None and second_pass_filter(measured, plan) is not None,
    }
    report["within_tolerance"] = (
        achieved is not None and target is not None and abs(achieved - target) <= TOLERANCE_LU
    ) or not report["normalized"]
    return report
