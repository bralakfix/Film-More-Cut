"""Mide las curvas de los fundidos a negro y a blanco de `xfade` para que su shader de vista previa las reproduzca.

FFmpeg mezcla en YUV con unas ponderaciones que no son un fundido lineal. Se renderiza la transición sobre dos imágenes
conocidas (A y B), se resuelve por mínimos cuadrados cuánto pesan A, B y la constante en cada canal para 21 valores de
progreso y se guardan las tablas (scripts/fade_tables.json) que usa scripts/gen_builtin_plugins.py.

Requiere scripts/parity_prep.py ejecutado antes (genera temp/parity/A.png y B.png). Uso:
  .\\.venv\\Scripts\\python.exe scripts\\measure_fades.py
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

from vedit_engine.media import ffmpeg
from vedit_engine.plugins import PluginCatalog

ROOT = Path(__file__).resolve().parents[1]
P = ROOT / "temp" / "parity"
FF = str(ffmpeg.find_ffmpeg().ffmpeg)
W, H, STEPS = 640, 360, 20
TO_YUV = (
    "format=rgb24,scale=in_range=pc:out_range=tv:out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int,format=yuv420p,"
    "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"
)
TO_RGB = "scale=in_color_matrix=bt709:in_range=tv:out_range=pc:flags=accurate_rnd+full_chroma_int,format=rgb24"


def raw(path: Path) -> np.ndarray:
    out = subprocess.run(
        [FF, "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    )
    return np.frombuffer(out.stdout, dtype=np.uint8).reshape(H, W, 3).astype(float)


def frames(cat: PluginCatalog, name: str) -> np.ndarray:
    xfade = cat.transition_filter(f"builtin.transition.{name}", {}, "1")
    out = subprocess.run(
        [FF, "-v", "error", "-y", "-loop", "1", "-framerate", str(STEPS), "-t", "1", "-i", str(P / "A.png"), "-loop", "1",
         "-framerate", str(STEPS), "-t", "1", "-i", str(P / "B.png"), "-filter_complex",
         f"[0]{TO_YUV}[a];[1]{TO_YUV}[b];[a][b]{xfade},{TO_RGB}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    )  # fmt: skip
    return np.frombuffer(out.stdout, dtype=np.uint8).reshape(-1, H, W, 3).astype(float)


def main() -> None:
    cat = PluginCatalog.load()
    a, b = raw(P / "A.png"), raw(P / "B.png")
    tables: dict = {}
    for name in ("fadeblack", "fadewhite"):
        fr = frames(cat, name)
        rows = []
        for i in range(STEPS):
            per = []
            for ch in range(3):
                x = np.stack([a[..., ch].ravel(), b[..., ch].ravel(), np.ones(W * H)], axis=1)
                sol, *_ = np.linalg.lstsq(x, fr[i][..., ch].ravel(), rcond=None)
                per.append(sol)
            rows.append(np.mean(per, axis=0))  # el mismo peso para los tres canales (diferencias < 0,01)
        rows[0] = np.array([1.0, 0.0, 0.0])  # progreso 0: solo A
        rows.append(np.array([0.0, 1.0, 0.0]))  # progreso 1: solo B
        t = np.array(rows)
        tables[name] = {
            "step": 1 / STEPS,
            "wa": [round(float(v), 4) for v in t[:, 0]],
            "wb": [round(float(v), 4) for v in t[:, 1]],
            "k": [round(float(v) / 255, 4) for v in t[:, 2]],
        }
    (ROOT / "scripts" / "fade_tables.json").write_text(json.dumps(tables, indent=1), encoding="utf-8")
    print("Tablas guardadas en scripts/fade_tables.json")


if __name__ == "__main__":
    main()
