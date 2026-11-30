"""Exportación E5: rendimiento real de cada codificador en este equipo (alimenta docs/RENDIMIENTO.md).

Uso:  . .\\scripts\\env.ps1; .\\.venv\\Scripts\\python.exe scripts\\bench_export_e5.py [vídeo] [repeticiones]
Por defecto usa temp\\subs-repro\\prueba1_60s.mp4 (grabación de juego real, 1080p a 60 fps). Exporta un tramo de 10 s
con cada codificador (3 veces) y mide: tiempo total (incluida la verificación, que decodifica el archivo entero), RAM
pico de los procesos de FFmpeg, núcleos de CPU usados (tiempo de CPU de FFmpeg ÷ tiempo real), uso y memoria de la GPU
(nvidia-smi cada 0,5 s), tamaño y la estimación de tamaño frente al real. Después, la estimación con el minuto entero.
Escribe los resultados en temp\\bench_e5.json. No toca proyectos ni exportaciones del usuario.
"""

from __future__ import annotations

import json
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "python"))

from timeline_helpers import edit, make_doc  # noqa: E402

from vedit_core import timebase as tb  # noqa: E402
from vedit_engine.media import ffmpeg  # noqa: E402
from vedit_engine.render import ExportSettings, build_plan, run_export  # noqa: E402
from vedit_engine.render.estimate import bitrate_estimate, sample_estimate  # noqa: E402

SEC = tb.FLICKS_PER_SECOND
BASE = {"id": "bench", "width": 1920, "height": 1080, "encoder": "libx264", "quality": "high", "fit": "contain"}
# (nombre, ajustes sobre BASE)
CASES = [
    ("H.264 CPU (libx264)", {}),
    ("H.265 CPU (libx265)", {"encoder": "libx265"}),
    ("H.264 GPU (NVENC)", {"encoder": "h264_nvenc"}),
    ("H.265 GPU (NVENC)", {"encoder": "hevc_nvenc"}),
    ("VP9 (WebM)", {"container": "webm"}),
    ("ProRes 422 HQ (MOV)", {"container": "mov", "encoder": "prores_ks"}),
    ("DNxHR HQ (MOV)", {"container": "mov", "encoder": "dnxhd"}),
    ("CineForm (MOV)", {"container": "mov", "encoder": "cfhd"}),
    ("GIF 480×270 a 15 fps", {"container": "gif", "width": 480, "height": 270, "fps": {"num": 15, "den": 1}}),
    ("MP3 (solo audio)", {"container": "mp3"}),
]


class Sampler:
    """Muestrea los procesos hijos (FFmpeg) y la GPU mientras corre una exportación."""

    def __init__(self) -> None:
        self.me = psutil.Process()
        self.stop = threading.Event()
        self.rss_peak = 0
        self.cpu: dict[int, float] = {}  # pid -> segundos de CPU (último valor visto)
        self.gpu_util: list[int] = []
        self.gpu_mem_peak = 0
        self.threads = [threading.Thread(target=self._procs, daemon=True), threading.Thread(target=self._gpu, daemon=True)]

    def _procs(self) -> None:
        while not self.stop.is_set():
            rss = 0
            for child in self.me.children(recursive=True):
                try:
                    if child.name().lower().startswith("ffmpeg"):
                        rss += child.memory_info().rss
                        t = child.cpu_times()
                        self.cpu[child.pid] = t.user + t.system
                except psutil.Error:
                    continue
            self.rss_peak = max(self.rss_peak, rss)
            self.stop.wait(0.1)

    def _gpu(self) -> None:
        while not self.stop.is_set():
            try:
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                ).stdout.strip()  # fmt: skip
                util, mem = (int(x) for x in out.split(","))
                self.gpu_util.append(util)
                self.gpu_mem_peak = max(self.gpu_mem_peak, mem)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            self.stop.wait(0.5)

    def __enter__(self) -> Sampler:
        for t in self.threads:
            t.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.stop.set()
        for t in self.threads:
            t.join()


def measure(doc: dict, st: ExportSettings, out: Path, name: str) -> dict:
    plan = build_plan(doc, st)
    gpu_idle = _gpu_mem()
    with Sampler() as s:
        t0 = time.perf_counter()
        report = run_export(plan, out, out / "t", name)
        wall = time.perf_counter() - t0
    Path(report["path"]).unlink()
    return {
        "ok": report["ok"],
        "wall_s": wall,
        "size_bytes": report["size_bytes"],
        "rss_peak_mb": s.rss_peak / 2**20,
        "cores": sum(s.cpu.values()) / wall,
        "gpu_util_avg": statistics.mean(s.gpu_util) if s.gpu_util else None,
        "gpu_mem_extra_mb": max(0, s.gpu_mem_peak - gpu_idle) if s.gpu_util else None,
    }


def _gpu_mem() -> int:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout  # fmt: skip
        return int(out.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def estimate(doc: dict, st: ExportSettings, end: int, tmp: Path) -> tuple[dict, float]:
    t0 = time.perf_counter()
    est = bitrate_estimate(build_plan(doc, st)) or sample_estimate(doc, st, 0, end, tmp)
    return est, time.perf_counter() - t0


def main() -> None:
    video = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "temp" / "subs-repro" / "prueba1_60s.mp4"
    reps = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    doc, ids = make_doc({video.name: video}, [video.name])
    doc["settings"].update(width=1920, height=1080, fps={"num": 60, "den": 1})
    clip10, _ = edit(doc, op="clip.add", media_id=ids[video.name], start=0, source_in=20 * SEC, duration=10 * SEC)
    full, _ = edit(doc, op="clip.add", media_id=ids[video.name], start=0, duration=60 * SEC)
    results: dict = {"ffmpeg": ffmpeg.version(), "video": str(video), "reps": reps, "cases": {}, "long": {}}
    print(f"FFmpeg {ffmpeg.version()} · {video.name}: tramo de 10 s (de 20 a 30 s) a 1920×1080 y 60 fps, {reps} repeticiones\n")
    with tempfile.TemporaryDirectory(dir=ROOT / "temp") as tmp_:
        tmp = Path(tmp_)
        for name, over in CASES:
            st = ExportSettings.from_profile(BASE, **over)
            runs = [measure(clip10, st, tmp / "x", f"r{i}") for i in range(reps)]
            est, est_s = estimate(clip10, st, 10 * SEC, tmp / "e")
            walls = [r["wall_s"] for r in runs]
            med = statistics.median(walls)
            size = statistics.median(r["size_bytes"] for r in runs)
            row = {
                "ok": all(r["ok"] for r in runs),
                "wall_median_s": round(med, 2), "wall_min_s": round(min(walls), 2), "wall_max_s": round(max(walls), 2),
                "realtime_x": round(10 / med, 2),
                "size_mb": round(size / 2**20, 2),
                "rss_peak_mb": round(max(r["rss_peak_mb"] for r in runs)),
                "cores": round(statistics.median(r["cores"] for r in runs), 1),
                "gpu_util_avg": round(statistics.median(r["gpu_util_avg"] for r in runs if r["gpu_util_avg"] is not None), 0)
                if any(r["gpu_util_avg"] is not None for r in runs) else None,
                "gpu_mem_extra_mb": max((r["gpu_mem_extra_mb"] or 0) for r in runs),
                "estimate_method": est["method"], "estimate_mb": round(est["bytes"] / 2**20, 2),
                "estimate_low_mb": round(est["low"] / 2**20, 2), "estimate_high_mb": round(est["high"] / 2**20, 2),
                "estimate_error_pct": round((est["bytes"] - size) / size * 100, 1), "estimate_s": round(est_s, 1),
                "in_range": est["low"] <= size <= est["high"],
            }  # fmt: skip
            results["cases"][name] = row
            print(f"{name:<24} {med:6.1f} s ({min(walls):.1f}–{max(walls):.1f})  {10 / med:5.2f}× t. real  "
                  f"{row['size_mb']:8.2f} MB  RAM {row['rss_peak_mb']:5} MB  CPU {row['cores']:4.1f} núcl.  "
                  f"GPU {row['gpu_util_avg']}% +{row['gpu_mem_extra_mb']} MB  est. {row['estimate_error_pct']:+.1f} % "
                  f"({est['method']}, {'dentro' if row['in_range'] else 'FUERA'} del margen)  {'' if row['ok'] else 'VERIFICACIÓN FALLIDA'}",
                  flush=True)  # fmt: skip
        # Estimación con el minuto entero (lo que vería el usuario en un montaje real), una vez.
        for name, over in (("H.264 CPU (libx264)", {}), ("H.264 GPU (NVENC)", {"encoder": "h264_nvenc"})):
            st = ExportSettings.from_profile(BASE, **over)
            est, est_s = estimate(full, st, 60 * SEC, tmp / "e")
            real = measure(full, st, tmp / "x", "largo")
            err = (est["bytes"] - real["size_bytes"]) / real["size_bytes"] * 100
            results["long"][name] = {
                "estimate_mb": round(est["bytes"] / 2**20, 1), "low_mb": round(est["low"] / 2**20, 1),
                "high_mb": round(est["high"] / 2**20, 1), "real_mb": round(real["size_bytes"] / 2**20, 1),
                "error_pct": round(err, 1), "estimate_s": round(est_s, 1), "export_s": round(real["wall_s"], 1),
                "in_range": est["low"] <= real["size_bytes"] <= est["high"],
            }  # fmt: skip
            print(f"60 s · {name:<20} estimado {est['bytes'] / 2**20:.1f} MB ({est['low'] / 2**20:.1f}–"
                  f"{est['high'] / 2**20:.1f}) en {est_s:.1f} s · real {real['size_bytes'] / 2**20:.1f} MB en "
                  f"{real['wall_s']:.1f} s · error {err:+.1f} %", flush=True)  # fmt: skip
    (ROOT / "temp" / "bench_e5.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
