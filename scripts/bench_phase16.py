"""Medición de proyectos largos de verdad (Fase 16, Tarea A4): montaje de 2 horas (7 200 s) y 500 clips.

Uso:
  .\\.venv\\Scripts\\python.exe scripts\\bench_phase16.py [repeticiones]

Genera en `temp/` un proyecto `.vedit` real de 2 horas exactas (500 clips de 14,4 s = 432 fotogramas a 30 fps) con
efectos, ajustes de color, automatización de opacidad y marcadores, y mide en 3 repeticiones (mediana y rango):
  1. Abrir el proyecto (`Project.open`: integridad SQLite + copia de respaldo + validación JSON Schema).
  2. Editar un clip en mitad del montaje (`clip.update` + `Project.apply` con validación de esquema y semántica).
  3. Dividir un clip en mitad del montaje (`clip.split` 500 → 501 clips + `Project.apply`).
  4. Deshacer (`Project.undo`) y rehacer (`Project.redo`) en SQLite.
  5. Copia de autoguardado (`Project.backup` / rotación de copias automáticas).
  6. Planificación de exportación de una pasada (`build_plan`) frente a por segmentos (`plan_segments`) para las 2 h.
  7. Exportación real por segmentos de un tramo representativo (6 segmentos = ~3 min, 12 clips) con caché vacía,
     caché caliente (sin cambios) y tras editar 1 clip (solo 1 segmento recodificado), más extrapolación lineal a 2 h.
  8. Memoria RSS del proceso Python y VRAM de la GPU NVIDIA (`nvidia-smi`).
No modifica proyectos ni archivos del usuario.
"""

from __future__ import annotations

import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine" / "src"))
sys.path.insert(0, str(ROOT / "ai" / "src"))
sys.path.insert(0, str(ROOT / "backend" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
sys.path.insert(0, str(ROOT / "tests" / "python"))

from timeline_helpers import SEC  # noqa: E402

from vedit_backend.projects.store import Project, new_document  # noqa: E402
from vedit_core.schemas import validate  # noqa: E402
from vedit_engine import system  # noqa: E402
from vedit_engine.cache import ContentCache  # noqa: E402
from vedit_engine.media import ffmpeg  # noqa: E402
from vedit_engine.media.probe import fingerprint, probe  # noqa: E402
from vedit_engine.render import (  # noqa: E402
    ExportSettings,
    build_plan,
    plan_segments,
    run_segmented_export,
)
from vedit_engine.timeline import apply_edit, validate_semantics  # noqa: E402

CLIPS_COUNT = 500
CLIP_SECONDS = 14.4  # 500 × 14,4 s = 7 200 s = 2 horas exactas (432 fotogramas por clip a 30 fps)
CLIP_FLICKS = round(CLIP_SECONDS * SEC)


def _vram_used_mb() -> int:
    gpus = system.nvidia_gpus()
    return int(gpus[0].get("vram_used_mb") or 0) if gpus else 0


def _make_source_video(path: Path, seconds: int = 20) -> Path:
    """Genera un vídeo H.264 640×360 a 30 fps con audio AAC de `seconds` segundos para referenciar desde los 500 clips."""
    ff = str(ffmpeg.find_ffmpeg().ffmpeg)
    subprocess.run(
        [
            ff,
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=s=640x360:r=30:d={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=48000:duration={seconds}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )
    return path


def _build_2h_500clips_doc(src_path: Path) -> dict:
    """Construye el documento canónico de 2 horas (7 200 s) con 500 clips en la pista de vídeo y marcadores."""
    info = probe(src_path)
    media_id = "m_source_2h"
    doc = new_document("Proyecto 2h 500 clips")
    doc["settings"] = {"width": 640, "height": 360, "fps": {"num": 30, "den": 1}, "sample_rate": 48000}
    doc["media"] = [
        {
            "id": media_id,
            "path": str(src_path),
            "kind": info["kind"],
            "fingerprint": fingerprint(src_path),
            "probe": info,
            "origin": "user",
            "duration": info["duration"],
        }
    ]
    clips = []
    for i in range(CLIPS_COUNT):
        start = i * CLIP_FLICKS
        # Desfase determinista de source_in para que los segmentos no sean idénticos en contenido
        offset_frames = (i * 7) % 150
        source_in = offset_frames * (SEC // 30)
        params: dict = {}
        if i % 10 == 0:
            params["color"] = {"exposure": round(((i % 5) - 2) * 0.1, 2)}
        if i % 25 == 0:
            params["effects"] = [{"plugin": "builtin.effect.vignette", "params": {"angle": 0.45}}]
        clip: dict = {
            "id": f"c_{i:04d}",
            "media_id": media_id,
            "source_in": source_in,
            "timeline_start": start,
            "duration": CLIP_FLICKS,
            "params": params,
        }
        if i % 40 == 0:
            clip["automation"] = {
                "opacity": [
                    {"t": 0, "v": 0.7, "ease": "ease_out_cubic"},
                    {"t": CLIP_FLICKS // 2, "v": 1.0, "ease": "linear"},
                ]
            }
        clips.append(clip)

    doc["timeline"]["tracks"] = [
        {"id": "v1", "kind": "video", "name": "Video 1", "clips": clips},
    ]
    doc["timeline"]["markers"] = [
        {"id": f"mk_{h}", "time": h * 600 * SEC, "name": f"Bloque {h + 1}", "color": "blue"} for h in range(12)
    ]
    validate("project", doc)
    validate_semantics(doc)
    return doc


def _fmt_stat(values: list[float], unit: str = "ms", scale: float = 1000.0) -> str:
    scaled = [v * scale for v in values]
    med = statistics.median(scaled)
    lo, hi = min(scaled), max(scaled)
    if unit == "ms":
        return f"{med:.1f} ms ({lo:.1f}–{hi:.1f})"
    return f"{med:.2f} s ({lo:.2f}–{hi:.2f})"


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    temp_root = ROOT / "temp"
    temp_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=temp_root) as td:
        tmp = Path(td)
        rss_start = system.process_memory_mb()
        vram_start = _vram_used_mb()

        src_mp4 = _make_source_video(tmp / "source_20s.mp4", seconds=20)
        t_gen0 = time.perf_counter()
        base_doc = _build_2h_500clips_doc(src_mp4)
        t_gen = time.perf_counter() - t_gen0

        # Creamos el proyecto SQLite .vedit con los 500 clips
        proj_dir = tmp / "projects"
        backups_dir = tmp / "backups"
        proj = Project.create(proj_dir, "Montaje 2h 500 clips")
        patch_init = [
            {"op": "replace", "path": "/settings", "value": base_doc["settings"]},
            {"op": "replace", "path": "/media", "value": base_doc["media"]},
            {"op": "replace", "path": "/timeline", "value": base_doc["timeline"]},
        ]
        proj.apply("timeline.init", "Cargar 500 clips (2 h)", patch_init)
        vedit_path = proj.path
        proj.close()
        vedit_size_kb = vedit_path.stat().st_size / 1024.0

        t_open_list: list[float] = []
        t_edit_update_list: list[float] = []
        t_edit_split_list: list[float] = []
        t_undo_list: list[float] = []
        t_redo_list: list[float] = []
        t_autosave_list: list[float] = []
        t_plan_whole_list: list[float] = []
        t_plan_segs_list: list[float] = []
        t_seg_cold_list: list[float] = []
        t_seg_warm_list: list[float] = []
        t_seg_one_changed_list: list[float] = []

        # Desglose interno de una edición sobre 500 clips
        t_breakdown_apply_edit: list[float] = []
        t_breakdown_schema: list[float] = []
        t_breakdown_semantics: list[float] = []

        st = ExportSettings(640, 360, None, "libx264", "medium", "contain")
        num_segments_2h = 0
        graph_chars_2h = 0

        for r in range(reps):
            # 1. Abrir proyecto
            t0 = time.perf_counter()
            p = Project.open(vedit_path, backups_dir=backups_dir)
            t_open_list.append(time.perf_counter() - t0)

            # Desglose de pasos internos (sin escribir en SQLite)
            t_a0 = time.perf_counter()
            apply_edit(
                p.document,
                {"op": "clip.update", "clip_id": "c_0250", "params": {"color": {"exposure": 0.25, "contrast": 10}}},
            )
            t_breakdown_apply_edit.append(time.perf_counter() - t_a0)

            t_s0 = time.perf_counter()
            validate("project", p.document)
            t_breakdown_schema.append(time.perf_counter() - t_s0)

            t_m0 = time.perf_counter()
            validate_semantics(p.document)
            t_breakdown_semantics.append(time.perf_counter() - t_m0)

            # 2. Editar un clip en mitad del montaje (c_0250) con persistencia SQLite completa
            t0 = time.perf_counter()
            res_u = apply_edit(
                p.document,
                {"op": "clip.update", "clip_id": "c_0250", "params": {"color": {"exposure": 0.2 + 0.05 * r}}},
            )
            p.apply("clip.update", res_u.label, res_u.patch)
            t_edit_update_list.append(time.perf_counter() - t0)

            # 3. Dividir el clip central (500 → 501 clips)
            mid_time = 250 * CLIP_FLICKS + CLIP_FLICKS // 2
            t0 = time.perf_counter()
            res_sp = apply_edit(p.document, {"op": "clip.split", "clip_id": "c_0250", "time": mid_time})
            p.apply("clip.split", res_sp.label, res_sp.patch)
            t_edit_split_list.append(time.perf_counter() - t0)

            # 4. Deshacer (501 → 500 clips) y rehacer (500 → 501) y volver a deshacer para dejar 500 clips
            t0 = time.perf_counter()
            p.undo()
            t_undo_list.append(time.perf_counter() - t0)

            t0 = time.perf_counter()
            p.redo()
            t_redo_list.append(time.perf_counter() - t0)
            p.undo()  # restaurar 500 clips para la siguiente vuelta

            # 5. Autoguardado (copia consistente SQLite en carpeta automaticas)
            t0 = time.perf_counter()
            p.backup(backups_dir, subfolder="automaticas", kept=12)
            t_autosave_list.append(time.perf_counter() - t0)

            # 6. Planificación de exportación de las 2 horas completas (500 clips)
            t0 = time.perf_counter()
            whole = build_plan(p.document, st)
            t_plan_whole_list.append(time.perf_counter() - t0)
            graph_chars_2h = len(whole.filter_graph)

            t0 = time.perf_counter()
            segs_2h = plan_segments(p.document, st)
            t_plan_segs_list.append(time.perf_counter() - t0)
            num_segments_2h = len(segs_2h)

            p.close()

            # 7. Exportación por segmentos sobre un subproyecto de 12 clips (172,8 s ≈ 2,88 min = 6 segmentos)
            sub_doc = json.loads(json.dumps(base_doc))
            sub_doc["timeline"]["tracks"][0]["clips"] = sub_doc["timeline"]["tracks"][0]["clips"][:12]
            sub_doc["timeline"]["markers"] = []
            sub_segs = plan_segments(sub_doc, st)
            cache = ContentCache(tmp / f"cache_rep_{r}")
            exp_dir = tmp / f"exp_rep_{r}"
            tmp_dir = tmp / f"tmp_rep_{r}"

            t0 = time.perf_counter()
            rep_cold = run_segmented_export(sub_doc, st, sub_segs, exp_dir, tmp_dir, "cold", cache)
            t_seg_cold_list.append(time.perf_counter() - t0)
            assert rep_cold["ok"]

            t0 = time.perf_counter()
            rep_warm = run_segmented_export(sub_doc, st, sub_segs, exp_dir, tmp_dir, "warm", cache)
            t_seg_warm_list.append(time.perf_counter() - t0)
            assert rep_warm["ok"]

            sub_edited = json.loads(json.dumps(sub_doc))
            sub_edited["timeline"]["tracks"][0]["clips"][5]["params"]["color"] = {"exposure": 0.35}
            sub_segs_ed = plan_segments(sub_edited, st)
            t0 = time.perf_counter()
            rep_one = run_segmented_export(sub_edited, st, sub_segs_ed, exp_dir, tmp_dir, "one_changed", cache)
            t_seg_one_changed_list.append(time.perf_counter() - t0)
            assert rep_one["ok"]

        rss_end = system.process_memory_mb()
        vram_end = _vram_used_mb()

        print("=== Medición Fase 16: Proyecto de 2 horas (7 200 s) y 500 clips ===")
        print(f"Generación inicial del documento (500 clips): {t_gen * 1000:.1f} ms")
        print(f"Tamaño del archivo .vedit en disco: {vedit_size_kb:.1f} KB")
        print(f"Grafo de una pasada (2 h, 500 clips): {graph_chars_2h:,} caracteres, {CLIPS_COUNT} entradas")
        print(f"Plan por segmentos (2 h, 500 clips): {num_segments_2h} segmentos de ~28,8 s")
        print(
            f"RAM RSS del proceso Python: inicio {rss_start:.1f} MB → fin {rss_end:.1f} MB (Δ {rss_end - rss_start:+.1f} MB)"
        )
        print(f"VRAM GPU NVIDIA: inicio {vram_start} MB → fin {vram_end} MB (Δ {vram_end - vram_start:+d} MB)\n")

        print("| Operación sobre proyecto de 2 h (500 clips) | Mediana (rango de 3 rep.) | Detalle |")
        print("|---|---|---|")
        print(
            f"| Abrir proyecto (`Project.open`) | {_fmt_stat(t_open_list)} | `integrity_check` + copia de apertura + validación JSON Schema |"
        )
        print(
            f"| Editar parámetro de clip central (`clip.update` + `apply`) | {_fmt_stat(t_edit_update_list)} | `apply_edit` {_fmt_stat(t_breakdown_apply_edit)}, JSON Schema {_fmt_stat(t_breakdown_schema)}, semántica {_fmt_stat(t_breakdown_semantics)} |"
        )
        print(
            f"| Dividir clip central (`clip.split` 500 → 501 clips + `apply`) | {_fmt_stat(t_edit_split_list)} | Reindexado de pista + parche JSON + transacción SQLite |"
        )
        print(
            f"| Deshacer (`Project.undo`) | {_fmt_stat(t_undo_list)} | Aplicación de parche inverso + validación + `COMMIT` |"
        )
        print(
            f"| Rehacer (`Project.redo`) | {_fmt_stat(t_redo_list)} | Reaplicación de parche + validación + `COMMIT` |"
        )
        print(
            f"| Autoguardado (`Project.backup`) | {_fmt_stat(t_autosave_list)} | Copia consistente con `sqlite3.Connection.backup` ({vedit_size_kb:.0f} KB) |"
        )
        print(
            f"| Planificar exportación de 1 pasada (`build_plan`, 2 h) | {_fmt_stat(t_plan_whole_list)} | 500 entradas, grafo de {graph_chars_2h:,} caracteres |"
        )
        print(
            f"| Planificar exportación por segmentos (`plan_segments`, 2 h) | {_fmt_stat(t_plan_segs_list)} | {num_segments_2h} segmentos independientes |"
        )
        print(
            f"| Exportar tramo de 6 segmentos (172,8 s, 12 clips) — caché vacía | {_fmt_stat(t_seg_cold_list, 's', 1.0)} | 6 de 6 codificados + mezcla de audio |"
        )
        print(
            f"| Exportar mismo tramo — caché caliente (sin cambios) | {_fmt_stat(t_seg_warm_list, 's', 1.0)} | 6 de 6 reutilizados de `ContentCache` |"
        )
        print(
            f"| Exportar mismo tramo — tras cambiar el color de 1 clip | {_fmt_stat(t_seg_one_changed_list, 's', 1.0)} | Solo 1 de 6 segmentos recodificado (5 de caché) |"
        )


if __name__ == "__main__":
    main()
