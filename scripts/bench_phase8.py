"""Mide la exportación por segmentos con caché frente a la exportación de una vez (alimenta docs/RENDIMIENTO.md).

Uso:  .\\.venv\\Scripts\\python.exe scripts\\bench_phase8.py [minutos]
Monta N minutos con clips de 10 s de `long_720p.mp4` (con su audio; cada clip parte de un punto distinto, así que ningún
trozo se repite y la caché vacía no reutiliza nada), exporta a 1080p H.264 y compara:
  1. una sola pasada (antes),
  2. por segmentos con la caché vacía,
  3. por segmentos sin cambios,
  4. por segmentos tras cambiar el color de UN clip,
  5. de una vez tras ese mismo cambio (lo que costaba antes).
No toca proyectos ni exportaciones del usuario.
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
from timeline_helpers import SEC, edit, make_doc  # noqa: E402

from vedit_engine.cache import ContentCache  # noqa: E402
from vedit_engine.media import ffmpeg  # noqa: E402
from vedit_engine.render import ExportSettings, build_plan, plan_segments, run_export, run_segmented_export  # noqa: E402


def build(minutes: int):
    media = make_fixtures.build()
    doc, ids = make_doc(media, ["long_720p.mp4"])
    for k in range(minutes * 6):
        doc, _ = edit(
            doc,
            op="clip.add",
            media_id=ids["long_720p.mp4"],
            start=k * 10 * SEC,
            source_in=SEC * ((k * 7) % 300) // 30,
            duration=10 * SEC,
        )
    return doc


def main() -> None:
    minutes = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    doc = build(minutes)
    st = ExportSettings(1920, 1080, None, "libx264", "medium", "contain")
    segs = plan_segments(doc, st)
    whole_plan = build_plan(doc, st)
    print(
        f"FFmpeg {ffmpeg.version()} · {minutes} min · {len(doc['timeline']['tracks'][0]['clips'])} clips · 1080p libx264 medio"
    )
    print(f"Una pasada: {len(whole_plan.inputs)} entradas y un grafo de {len(whole_plan.filter_graph):,} caracteres.")
    print(
        f"Por segmentos: {len(segs)} trozos de {min(s.duration for s in segs) / SEC:.0f}–{max(s.duration for s in segs) / SEC:.0f} s.\n"
    )
    rows = []
    with tempfile.TemporaryDirectory(dir=ROOT / "temp") as tmp:
        tmp = Path(tmp)
        cache = ContentCache(tmp / "cache")

        def whole(label, d):
            t0 = time.perf_counter()
            r = run_export(build_plan(d, st), tmp / "exports", tmp / "temp", label)
            rows.append((label, time.perf_counter() - t0, "—", r["ok"], r["size_bytes"]))

        def seg(label, d):
            t0 = time.perf_counter()
            r = run_segmented_export(d, st, plan_segments(d, st), tmp / "exports", tmp / "temp", label, cache)
            s = r["segments"]
            rows.append(
                (
                    label,
                    time.perf_counter() - t0,
                    f"{s['cached']} de {s['total']} de la caché",
                    r["ok"],
                    r["size_bytes"],
                )
            )
            print(
                f"  [{label}] audio {s['audio_s']} s · pegar {s['mux_s']} s · verificar {s['verify_s']} s · trozos {s['render_s']} s",
                flush=True,
            )

        whole("1. una pasada", doc)
        seg("2. segmentos, caché vacía", doc)
        seg("3. segmentos, sin cambios", doc)
        clip = doc["timeline"]["tracks"][0]["clips"][len(doc["timeline"]["tracks"][0]["clips"]) // 2]
        edited, _ = edit(doc, op="clip.update", clip_id=clip["id"], params={"color": {"exposure": 0.3}})
        seg("4. segmentos, un clip cambiado", edited)
        whole("5. una pasada, un clip cambiado", edited)
    print(f"{'caso':<36}{'tiempo':>9}{'× tiempo real':>15}  {'caché':<22}{'tamaño':>10}")
    for label, secs, cached, ok, size in rows:
        print(
            f"{label:<36}{secs:>8.1f}s{minutes * 60 / secs:>14.2f}×  {cached:<22}{size / 2**20:>8.1f} MB {'' if ok else '¡FALLÓ!'}"
        )


if __name__ == "__main__":
    main()
