"""Benchmark de la Fase 6 (efectos, máscara, zoom, transiciones y gráficos) sobre exportaciones reales a 1080p.

Uso:  .\\.venv\\Scripts\\python.exe scripts\\bench_phase6.py
Resultados en temp\\bench_phase6.json y en pantalla (alimenta docs/RENDIMIENTO.md).
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "python"))

from p6_helpers import ensure_renderer, ff  # noqa: E402
from timeline_helpers import SEC, edit, make_doc  # noqa: E402

from vedit_engine.graphics import SceneJob, render_frames  # noqa: E402
from vedit_engine.render import ExportSettings, build_plan, run_export  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="bench6_", dir=ROOT / "temp"))
RESULT: dict = {}
HD = {"width": 1920, "height": 1080}


def settings(**kw) -> ExportSettings:
    base = {**HD, "fps": None, "encoder": "libx264", "quality": "low", "fit": "contain"}
    return ExportSettings(**{**base, **kw})


def timed_export(doc: dict, name: str) -> float:
    plan = build_plan(doc, settings())
    t = time.perf_counter()
    run_export(plan, TMP / "exp", TMP / "tmp", name, scene_cache=TMP / "scenes")
    return time.perf_counter() - t


def make_source(name: str, seconds: int) -> Path:
    path = TMP / f"{name}.mp4"
    subprocess.run(
        [ff(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=1920x1080:r=30:d={seconds}", "-c:v", "libx264", "-preset",
         "ultrafast", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )  # fmt: skip
    return path


def main() -> None:
    ensure_renderer()
    src = make_source("hd10", 10)
    doc, ids = make_doc({"s": src}, ["s"])
    doc, info = edit(doc, op="clip.add", media_id=ids["s"], start=0)
    cid = info["clip_id"]
    base = timed_export(doc, "base")
    RESULT["base_1080p_10s_s"] = round(base, 1)
    print(f"Base (sin efectos): {base:.1f} s")

    def variant(label: str, d: dict) -> None:
        t = timed_export(d, label)
        RESULT.setdefault("clip_features_s", {})[label] = {
            "seconds": round(t, 1),
            "overhead_pct": round((t / base - 1) * 100),
        }
        print(f"  {label:<28} {t:5.1f} s  ({(t / base - 1) * 100:+.0f} %)")

    def fx(*items):
        return edit(
            doc,
            op="clip.update",
            clip_id=cid,
            params={"effects": [{"plugin": f"builtin.effect.{n}", "params": p} for n, p in items]},
        )[0]

    print("Efectos y recortes (por 10 s de video 1080p):")
    variant("grayscale", fx(("grayscale", {})))
    variant("sepia (RGB)", fx(("sepia", {})))
    variant("blur sigma 6", fx(("blur", {"amount": 6})))
    variant("sharpen", fx(("sharpen", {"amount": 0.8})))
    variant("pixelate 24", fx(("pixelate", {"block": 24})))
    variant("chroma-key", fx(("chroma-key", {})))
    variant("3 efectos", fx(("grayscale", {}), ("blur", {"amount": 3}), ("sharpen", {"amount": 0.5})))
    variant(
        "máscara elipse",
        edit(
            doc,
            op="clip.update",
            clip_id=cid,
            params={"mask": {"shape": "ellipse", "w": 0.6, "h": 0.8, "feather": 0.1}},
        )[0],
    )
    variant("zoom fijo 2×", edit(doc, op="clip.update", clip_id=cid, params={"zoom": 2})[0])
    variant(
        "zoom animado (Ken Burns)",
        edit(
            doc,
            op="clip.automation.set",
            clip_id=cid,
            param="zoom",
            points=[{"t": 0, "v": 1.0}, {"t": 10 * SEC, "v": 1.4}],
        )[0],
    )

    # Transiciones: dos clips de 5 s con y sin transición de 1 s
    two, ids2 = make_doc({"s": src}, ["s"])
    two, a = edit(two, op="clip.add", media_id=ids2["s"], start=0, duration=5 * SEC)
    two, b = edit(
        two,
        op="clip.add",
        media_id=ids2["s"],
        start=5 * SEC,
        source_in=5 * SEC,
        duration=5 * SEC,
        track_id=a["track_id"],
    )
    cut = timed_export(two, "cut")
    RESULT["transitions_s"] = {"hard_cut": round(cut, 1)}
    print(f"Transiciones (2 clips de 5 s, 1080p): corte directo {cut:.1f} s")
    for name in ("crossfade", "wipeleft", "slideleft", "fadeblack"):
        d, _ = edit(two, op="transition.set", clip_id=b["clip_id"], plugin=f"builtin.transition.{name}", duration=SEC)
        t = timed_export(d, f"tr_{name}")
        RESULT["transitions_s"][name] = {"seconds": round(t, 1), "overhead_s": round(t - cut, 1)}
        print(f"  {name:<12} {t:5.1f} s  ({t - cut:+.1f} s)")

    # Gráficos: Electron dibuja los fotogramas con transparencia
    print("Gráficos (Electron, 1080p):")
    scene_doc, _ = edit(
        doc,
        op="graphic.add",
        start=0,
        duration=5 * SEC,
        template={"id": "builtin.graphics.lower-third", "params": {"name": "Ada", "role": "Matemática"}},
    )
    clip = [c for t in scene_doc["timeline"]["tracks"] if t["kind"] == "graphics" for c in t["clips"]][0]
    animated = SceneJob(clip["scene"], 1920, 1080, [round(k * SEC / 30) for k in range(150)])
    t = time.perf_counter()
    render_frames(animated, TMP / "frames_cold")
    cold = time.perf_counter() - t
    t = time.perf_counter()
    render_frames(animated, TMP / "frames_cold")
    warm = time.perf_counter() - t
    static = SceneJob(
        {
            "schema_version": 1,
            "nodes": [{"id": "r", "type": "shape", "shape": "rect", "width": 0.3, "height": 0.1, "fill": "#ff0000"}],
        },
        1920,
        1080,
        [0],
    )
    t = time.perf_counter()
    render_frames(static, TMP / "frames_static")
    one = time.perf_counter() - t
    RESULT["scenes"] = {
        "frames": 150,
        "render_s": round(cold, 1),
        "fps_render": round(150 / cold, 1),
        "cached_s": round(warm, 2),
        "single_frame_s": round(one, 1),
    }
    print(
        f"  150 fotogramas animados: {cold:.1f} s ({150 / cold:.0f} f/s); desde la caché {warm:.2f} s; un fotograma (arranque incluido) {one:.1f} s"
    )
    with_scene = timed_export(scene_doc, "scene_export")
    RESULT["scenes"]["export_with_5s_lower_third_s"] = round(with_scene, 1)
    RESULT["scenes"]["export_overhead_s"] = round(with_scene - base, 1)
    print(f"  Exportación de 10 s con un rótulo de 5 s: {with_scene:.1f} s ({with_scene - base:+.1f} s sobre la base)")

    (ROOT / "temp" / "bench_phase6.json").write_text(json.dumps(RESULT, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
