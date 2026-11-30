"""Mide lo que cuesta exportar con clips compuestos (secuencias anidadas, Fase 11) — alimenta docs/RENDIMIENTO.md.

Uso:  .\\.venv\\Scripts\\python.exe scripts\\bench_nested.py [repeticiones]
Montaje de 20 s a 1080p H.264 (CPU): `long_720p.mp4` (con su audio) y encima un título-imagen a media escala. Se compara:
  1. sin compuesto (los dos clips sueltos),
  2. con los dos dentro de un compuesto, caché vacía (renderiza el intermedio FFV1 y después la exportación),
  3. el mismo compuesto con el intermedio ya en la caché.
Anota el tiempo, el tamaño del intermedio y la diferencia de imagen media entre 1 y 2. No toca proyectos del usuario.
"""

from __future__ import annotations

import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
sys.path.insert(0, str(ROOT / "tests" / "python"))

import make_fixtures  # noqa: E402
import numpy as np  # noqa: E402
from timeline_helpers import SEC, edit, make_doc  # noqa: E402

from vedit_engine.cache import ContentCache  # noqa: E402
from vedit_engine.color.analysis import extract_frame  # noqa: E402
from vedit_engine.render import ExportSettings, build_plan, run_export  # noqa: E402
from vedit_engine.render.nested import render_nested  # noqa: E402

SETTINGS = ExportSettings(
    width=1920, height=1080, fps=None, encoder="libx264", quality="medium", fit="contain", segments="off"
)


def montage():
    media = make_fixtures.build()
    doc, ids = make_doc(media, ["long_720p.mp4", "frame.png"])
    doc, a = edit(doc, op="clip.add", media_id=ids["long_720p.mp4"], start=0, duration=20 * SEC)
    doc, t = edit(doc, op="track.add", kind="video")
    doc, b = edit(doc, op="clip.add", media_id=ids["frame.png"], track_id=t["track_id"], start=0, duration=20 * SEC)
    doc, _ = edit(doc, op="clip.update", clip_id=b["clip_id"], params={"scale": 0.5, "x": 0.2})
    nested, _ = edit(doc, op="clip.compound", clip_ids=[a["clip_id"], b["clip_id"]])
    return doc, nested


def export(doc, cache: ContentCache, work: Path, name: str) -> tuple[float, float, dict, Path]:
    t0 = time.perf_counter()
    flat, info = render_nested(doc, SETTINGS, cache, work / "tmp")
    t1 = time.perf_counter()
    report = run_export(build_plan(flat, SETTINGS), work / "out", work / "tmp", name)
    assert report["ok"], report["problems"]
    return t1 - t0, time.perf_counter() - t0, info, Path(report["path"])


def main(reps: int) -> None:
    doc, nested = montage()
    rows: dict[str, list[float]] = {"sin compuesto": [], "compuesto, caché vacía": [], "compuesto, en caché": []}
    pre: list[float] = []
    sizes: list[int] = []
    diffs: list[float] = []
    for r in range(reps):
        with tempfile.TemporaryDirectory(dir=ROOT / "temp") as tmp:
            work = Path(tmp)
            cache = ContentCache(work / "cache")
            _, total, _, flat_path = export(doc, cache, work, f"plano-{r}")
            rows["sin compuesto"].append(total)
            first, total, info, nested_path = export(nested, cache, work, f"anidado-{r}")
            assert info["nested_rendered"] == 1
            rows["compuesto, caché vacía"].append(total)
            pre.append(first)
            sizes.append(sum(p.stat().st_size for p in (work / "cache").rglob("*.mkv")))
            _, total, info, _ = export(nested, cache, work, f"otra-{r}")
            assert info["nested_rendered"] == 0
            rows["compuesto, en caché"].append(total)
            f1, f2 = (extract_frame(p, 10.0, 640).astype(float) for p in (flat_path, nested_path))
            diffs.append(float(np.abs(f1 - f2).mean()))
    for label, values in rows.items():
        print(f"{label:24s} mediana {statistics.median(values):6.2f} s  (rango {min(values):.2f}–{max(values):.2f})")
    print(f"intermedio: {statistics.median(pre):.2f} s, {statistics.median(sizes) / 2**20:.0f} MB por 20 s de 1080p")
    print(f"diferencia media de imagen (0–255) entre plano y compuesto: {max(diffs):.3f}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 3)
