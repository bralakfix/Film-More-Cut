"""Banco de pruebas del equipo básico simulado (ADR-0017, Tarea A8).

Simula en el equipo de desarrollo un PC básico según ADR-0017:
  - Afinidad de CPU restringida a 4 hilos lógicos (`psutil.Process().cpu_affinity([0, 1, 2, 3])`), heredada por todos
    los subprocesos hijos (`ffmpeg.exe`, trabajador de `faster-whisper` y `electron.exe`).
  - GPU NVIDIA oculta (`CUDA_VISIBLE_DEVICES=-1`, `OMP_NUM_THREADS=4`, `MKL_NUM_THREADS=4`).
  - Codificación exclusivamente por CPU (`libx264`), sin NVENC.

Uso:
  .\\.venv\\Scripts\\python.exe scripts\\bench_basic_pc.py [repeticiones=3] [segundos_asr=60]
  (Con `segundos_asr=600` transcribe los 10 minutos completos en cada repetición; por defecto mide 60 s = 2 ventanas
   completas de 30 s de `speech_600s.wav` en las 3 repeticiones y proyecta los 10 min a partir de la velocidad medida).

Mide (mediana y rango de N repeticiones):
  1. Abrir un proyecto SQLite `.vedit` de 500 clips (2 h) y editar el clip central.
  2. Crear proxys de edición por CPU (`libx264`) sobre un origen 1080p de 20 s: comparativa entre 540p (actual) y 360p
     (propuesta ADR-0017 para perfil básico).
  3. Transcribir por CPU (4 hilos, `int8`) con `whisper-small` y `whisper-large-v3-turbo` (carga, velocidad `× tiempo real`,
     tiempo para 10 min y RAM pico del subproceso trabajador).
  4. Exportar 20 s a 720p (1280×720) y 1080p (1920×1080) con `libx264` (calidad media, 4 hilos) y RAM pico de FFmpeg.
  5. RAM RSS pico del servicio Python y del árbol de procesos de Electron.
"""

from __future__ import annotations

import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil

# Condiciones de simulación de equipo básico (antes de importar módulos de IA/motor)
SIMULATED_AFFINITY = [0, 1, 2, 3]
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
os.environ["OMP_NUM_THREADS"] = "4"
os.environ["MKL_NUM_THREADS"] = "4"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine" / "src"))
sys.path.insert(0, str(ROOT / "ai" / "src"))
sys.path.insert(0, str(ROOT / "backend" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
sys.path.insert(0, str(ROOT / "tests" / "python"))

import make_fixtures  # noqa: E402
from p6_helpers import ensure_renderer  # noqa: E402
from timeline_helpers import SEC, edit, make_doc  # noqa: E402

from vedit_ai.asr import engine as asr_engine  # noqa: E402
from vedit_backend.projects.store import Project, new_document  # noqa: E402
from vedit_engine import hardware  # noqa: E402
from vedit_engine.cache import ContentCache  # noqa: E402
from vedit_engine.graphics import SceneJob, render_frames  # noqa: E402
from vedit_engine.media import derived, ffmpeg  # noqa: E402
from vedit_engine.media.probe import fingerprint, probe  # noqa: E402
from vedit_engine.render import ExportSettings, build_plan, run_export  # noqa: E402
from vedit_engine.timeline import apply_edit  # noqa: E402

CLIPS_COUNT = 500
CLIP_SECONDS = 14.4
CLIP_FLICKS = round(CLIP_SECONDS * SEC)


def _apply_basic_simulation() -> list[int]:
    proc = psutil.Process()
    try:
        proc.cpu_affinity(SIMULATED_AFFINITY)
        return list(proc.cpu_affinity() or SIMULATED_AFFINITY)
    except Exception:
        return SIMULATED_AFFINITY


class TreeMemoryTracker:
    """Muestrea en segundo plano la RAM RSS total (MB) de un proceso y todos sus hijos."""

    def __init__(self, pid: int | None = None, interval_s: float = 0.025) -> None:
        self.pid = pid
        self.interval_s = interval_s
        self.peak_mb = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def attach(self, proc: subprocess.Popen) -> None:
        self.pid = proc.pid
        if self._thread is None:
            self.start()

    def _sample_once(self) -> None:
        if self.pid is None:
            return
        try:
            root_p = psutil.Process(self.pid)
            procs = [root_p, *root_p.children(recursive=True)]
            total_rss = 0
            for p in procs:
                try:
                    total_rss += p.memory_info().rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            mb = total_rss / 2**20
            if mb > self.peak_mb:
                self.peak_mb = mb
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._sample_once()
            self._stop.wait(self.interval_s)
        self._sample_once()

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> float:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        self._sample_once()
        return round(self.peak_mb, 1)


def _make_1080p_source(path: Path, seconds: int = 20) -> Path:
    if path.is_file():
        return path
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
            f"testsrc2=s=1920x1080:r=30:d={seconds}",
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


def _build_500clips_doc(src_path: Path) -> dict:
    info = probe(src_path)
    media_id = "m_basic_500"
    doc = new_document("Proyecto 500 clips equipo basico")
    doc["settings"] = {"width": 1280, "height": 720, "fps": {"num": 30, "den": 1}, "sample_rate": 48000}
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
    clips = [
        {
            "id": f"c_{i:04d}",
            "media_id": media_id,
            "source_in": ((i * 7) % 150) * (SEC // 30),
            "timeline_start": i * CLIP_FLICKS,
            "duration": CLIP_FLICKS,
            "params": {"color": {"exposure": 0.1}} if i % 10 == 0 else {},
        }
        for i in range(CLIPS_COUNT)
    ]
    doc["timeline"]["tracks"] = [{"id": "v1", "kind": "video", "name": "Video 1", "clips": clips}]
    return doc


def _fmt_stat(values: list[float], unit: str = "s", scale: float = 1.0) -> str:
    scaled = [v * scale for v in values]
    med = statistics.median(scaled)
    lo, hi = min(scaled), max(scaled)
    if unit == "ms":
        return f"{med:.1f} ms ({lo:.1f}–{hi:.1f})"
    if unit == "MB":
        return f"{med:.0f} MB ({lo:.0f}–{hi:.0f})"
    return f"{med:.2f} s ({lo:.2f}–{hi:.2f})"


def _measure_electron_peak_mb(tmp: Path) -> tuple[float, float]:
    """Ejecuta un trabajo de renderizado de escena en Electron y muestrea el árbol de procesos de Electron."""
    ensure_renderer()
    scene = {
        "schema_version": 1,
        "nodes": [
            {
                "id": "bg",
                "type": "shape",
                "shape": "rect",
                "x": 0.5,
                "y": 0.5,
                "width_frac": 0.8,
                "height": 0.3,
                "fill": "#1e293b",
                "radius": 0.03,
            },
            {
                "id": "txt",
                "type": "text",
                "text": "Prueba de memoria Electron {value}",
                "font": "Montserrat",
                "style": "Bold",
                "size": 0.08,
                "color": "#ffffff",
                "keys": {"value": [{"t": 0, "v": 1}, {"t": SEC, "v": 30}]},
            },
        ],
    }
    times = [round(k * SEC / 15) for k in range(15)]
    peak_holder = [0.0]
    stop_ev = threading.Event()

    def _watch_children():
        me = psutil.Process()
        while not stop_ev.is_set():
            try:
                children = me.children(recursive=True)
                el_rss = sum(c.memory_info().rss for c in children if "electron" in c.name().lower())
                mb = el_rss / 2**20
                if mb > peak_holder[0]:
                    peak_holder[0] = mb
            except Exception:
                pass
            stop_ev.wait(0.02)

    watcher = threading.Thread(target=_watch_children, daemon=True)
    watcher.start()
    t0 = time.perf_counter()
    try:
        render_frames(SceneJob(scene, 1280, 720, times, verify=True), tmp / "electron_frames")
    finally:
        stop_ev.set()
        watcher.join(timeout=1.0)
    elapsed = time.perf_counter() - t0
    return elapsed, round(peak_holder[0], 1)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    affinity = _apply_basic_simulation()
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    asr_seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0

    hw = hardware.detect_hardware()
    temp_root = ROOT / "temp"
    temp_root.mkdir(parents=True, exist_ok=True)
    media_fixtures = make_fixtures.build()
    speech_wav = ROOT / "tests" / "fixtures" / "generated" / "speech" / "speech_600s.wav"

    service_tracker = TreeMemoryTracker(os.getpid(), interval_s=0.05)
    service_tracker.start()

    with tempfile.TemporaryDirectory(dir=temp_root) as td:
        tmp = Path(td)
        src_1080p = _make_1080p_source(tmp / "src_1080p_20s.mp4", seconds=20)
        info_1080p = probe(src_1080p)
        fp_1080p = fingerprint(src_1080p)

        # Preparar proyecto de 500 clips
        base_doc = _build_500clips_doc(media_fixtures["long_720p.mp4"])
        proj_dir = tmp / "proj_500"
        backups_dir = tmp / "backups_500"
        proj = Project.create(proj_dir, "Proyecto 500 clips basico")
        proj.apply(
            "timeline.init",
            "Inicializar 500 clips",
            [
                {"op": "replace", "path": "/settings", "value": base_doc["settings"]},
                {"op": "replace", "path": "/media", "value": base_doc["media"]},
                {"op": "replace", "path": "/timeline", "value": base_doc["timeline"]},
            ],
        )
        vedit_path = proj.path
        proj.close()

        # Listas de tiempos y memoria por repetición
        t_open_500: list[float] = []
        t_edit_500: list[float] = []
        t_proxy_540p: list[float] = []
        t_proxy_360p: list[float] = []
        size_proxy_540p_mb = 0.0
        size_proxy_360p_mb = 0.0

        t_asr_small_load: list[float] = []
        t_asr_small_trans: list[float] = []
        rt_asr_small: list[float] = []
        t_asr_small_10m_proj: list[float] = []
        ram_asr_small_mb: list[float] = []

        t_asr_turbo_load: list[float] = []
        t_asr_turbo_trans: list[float] = []
        rt_asr_turbo: list[float] = []
        t_asr_turbo_10m_proj: list[float] = []
        ram_asr_turbo_mb: list[float] = []

        t_exp_720p: list[float] = []
        ram_exp_720p_mb: list[float] = []
        t_exp_1080p: list[float] = []
        ram_exp_1080p_mb: list[float] = []

        t_electron_scene: list[float] = []
        ram_electron_mb: list[float] = []

        # Documento de 20 s para exportar 720p y 1080p
        exp_doc, exp_ids = make_doc(media_fixtures, ["long_720p.mp4"])
        exp_doc, _ = edit(exp_doc, op="clip.add", media_id=exp_ids["long_720p.mp4"], start=0)

        for r in range(reps):
            # 1. Abrir y editar proyecto de 500 clips
            t0 = time.perf_counter()
            p = Project.open(vedit_path, backups_dir=backups_dir)
            t_open_500.append(time.perf_counter() - t0)

            t0 = time.perf_counter()
            res_u = apply_edit(
                p.document,
                {"op": "clip.update", "clip_id": "c_0250", "params": {"color": {"exposure": 0.15 + 0.02 * r}}},
            )
            p.apply("clip.update", res_u.label, res_u.patch)
            t_edit_500.append(time.perf_counter() - t0)
            p.close()

            # 2. Crear proxy 540p (actual) y 360p (propuesta ADR-0017) con libx264 (4 hilos)
            cache_540 = ContentCache(tmp / f"cache_540_{r}")
            derived.PROXY_HEIGHT = 540
            t0 = time.perf_counter()
            p540_path, _ = derived.proxy(src_1080p, info_1080p, fp_1080p, cache_540, tmp / "tmp_p", "libx264")
            t_proxy_540p.append(time.perf_counter() - t0)
            size_proxy_540p_mb = p540_path.stat().st_size / 2**20

            cache_360 = ContentCache(tmp / f"cache_360_{r}")
            derived.PROXY_HEIGHT = 360
            t0 = time.perf_counter()
            p360_path, _ = derived.proxy(src_1080p, info_1080p, fp_1080p, cache_360, tmp / "tmp_p", "libx264")
            t_proxy_360p.append(time.perf_counter() - t0)
            size_proxy_360p_mb = p360_path.stat().st_size / 2**20
            derived.PROXY_HEIGHT = 540

            # 3. Transcripción por CPU (4 hilos, int8) con whisper-small y whisper-large-v3-turbo
            for model_id, load_l, trans_l, rt_l, proj_l, ram_l in (
                (
                    "whisper-small",
                    t_asr_small_load,
                    t_asr_small_trans,
                    rt_asr_small,
                    t_asr_small_10m_proj,
                    ram_asr_small_mb,
                ),
                (
                    "whisper-large-v3-turbo",
                    t_asr_turbo_load,
                    t_asr_turbo_trans,
                    rt_asr_turbo,
                    t_asr_turbo_10m_proj,
                    ram_asr_turbo_mb,
                ),
            ):
                tracker = TreeMemoryTracker(interval_s=0.05)
                res_asr = asr_engine.transcribe(
                    model_dir=ROOT / "models" / "whisper" / model_id,
                    ffmpeg=ffmpeg.find_ffmpeg().ffmpeg,
                    media_path=speech_wav,
                    temp_dir=tmp / "asr_tmp",
                    profile="es-MX",
                    device="cpu",
                    threads=4,
                    time_range=(0.0, asr_seconds) if asr_seconds < 590 else None,
                    on_process=tracker.attach,
                )
                peak_asr = tracker.stop()
                st = res_asr["stats"]
                load_l.append(float(st["load_s"]))
                trans_l.append(float(st["transcribe_s"]))
                rt = float(st["realtime_factor"])
                rt_l.append(rt)
                # Tiempo para 10 min (600 s) de audio = carga + 600 / realtime_factor
                proj_l.append(float(st["load_s"]) + (600.0 / rt))
                ram_l.append(peak_asr)

            # 4. Exportar 20 s a 720p y 1080p con libx264 (4 hilos, sin NVENC)
            for label, w, h, t_list, ram_list in (
                ("720p", 1280, 720, t_exp_720p, ram_exp_720p_mb),
                ("1080p", 1920, 1080, t_exp_1080p, ram_exp_1080p_mb),
            ):
                plan = build_plan(exp_doc, ExportSettings(w, h, None, "libx264", "medium", "contain"))
                ff_tracker = TreeMemoryTracker(os.getpid(), interval_s=0.025)
                ff_tracker.start()
                t0 = time.perf_counter()
                rep_exp = run_export(plan, tmp / f"exp_{label}_{r}", tmp / f"tmp_{label}_{r}", f"out_{label}")
                t_list.append(time.perf_counter() - t0)
                ram_list.append(ff_tracker.stop())
                assert rep_exp["ok"]

            # 5. Electron (renderizador de escenas + árbol Chromium)
            el_time, el_mb = _measure_electron_peak_mb(tmp / f"el_{r}")
            t_electron_scene.append(el_time)
            ram_electron_mb.append(el_mb)

        service_peak_mb = round(psutil.Process().memory_info().rss / 2**20, 1)
        service_tracker.stop()

        print("=== Banco de pruebas del equipo básico (SIMULADO en PC de desarrollo, Tarea A8) ===")
        print(
            f"Equipo anfitrión real: {hw['cpu']['name']} ({hw['cpu']['cores']} núcleos / {hw['cpu']['threads']} hilos), {hw['ram']['total_gb']} GB RAM"
        )
        print(
            f"Condiciones de la simulación: cpu_affinity={affinity} (4 hilos lógicos), CUDA_VISIBLE_DEVICES=-1, sin NVENC (solo libx264)"
        )
        print(f"Repeticiones: {reps} · Ventana ASR medida por pasada: {asr_seconds:.0f} s de speech_600s.wav\n")

        print(
            "| Operación (equipo básico simulado: 4 hilos CPU, sin GPU) | Mediana (rango de 3 rep.) | Detalle / RAM pico |"
        )
        print("|---|---|---|")
        print(
            f"| Abrir proyecto de 500 clips (2 h, `Project.open`) | {_fmt_stat(t_open_500, 'ms', 1000.0)} | `integrity_check` + copia + JSON Schema |"
        )
        print(
            f"| Editar clip central en proyecto de 500 clips (`clip.update`) | {_fmt_stat(t_edit_500, 'ms', 1000.0)} | Parche JSON + validación + SQLite |"
        )
        print(
            f"| Crear proxy 540p de origen 1080p 20 s (`libx264`, actual) | {_fmt_stat(t_proxy_540p)} | {20.0 / statistics.median(t_proxy_540p):.2f}× tiempo real · {size_proxy_540p_mb:.2f} MB |"
        )
        print(
            f"| Crear proxy 360p de origen 1080p 20 s (`libx264`, propuesta ADR-0017) | {_fmt_stat(t_proxy_360p)} | {20.0 / statistics.median(t_proxy_360p):.2f}× tiempo real · {size_proxy_360p_mb:.2f} MB |"
        )
        print(
            f"| Transcribir con `whisper-small` (CPU 4 hilos, `int8`) | {_fmt_stat(t_asr_small_10m_proj)} para 10 min | "
            f"Carga {_fmt_stat(t_asr_small_load)}, {statistics.median(rt_asr_small):.2f}× tiempo real ({_fmt_stat(t_asr_small_trans)} en {asr_seconds:.0f} s), RAM pico {_fmt_stat(ram_asr_small_mb, 'MB')} |"
        )
        print(
            f"| Transcribir con `whisper-large-v3-turbo` (CPU 4 hilos, `int8`) | {_fmt_stat(t_asr_turbo_10m_proj)} para 10 min | "
            f"Carga {_fmt_stat(t_asr_turbo_load)}, {statistics.median(rt_asr_turbo):.2f}× tiempo real ({_fmt_stat(t_asr_turbo_trans)} en {asr_seconds:.0f} s), RAM pico {_fmt_stat(ram_asr_turbo_mb, 'MB')} |"
        )
        print(
            f"| Exportar clip de 20 s a **720p** (`libx264`, calidad media, 4 hilos) | {_fmt_stat(t_exp_720p)} | "
            f"{600.0 / statistics.median(t_exp_720p):.1f} fps ({20.0 / statistics.median(t_exp_720p):.2f}× tiempo real), RAM pico árbol {_fmt_stat(ram_exp_720p_mb, 'MB')} |"
        )
        print(
            f"| Exportar clip de 20 s a **1080p** (`libx264`, calidad media, 4 hilos) | {_fmt_stat(t_exp_1080p)} | "
            f"{600.0 / statistics.median(t_exp_1080p):.1f} fps ({20.0 / statistics.median(t_exp_1080p):.2f}× tiempo real), RAM pico árbol {_fmt_stat(ram_exp_1080p_mb, 'MB')} |"
        )
        print(
            f"| RAM RSS del proceso servicio Python (tras 500 clips + pruebas) | {service_peak_mb:.1f} MB | Proceso principal del backend/motor |"
        )
        print(
            f"| RAM RSS pico del árbol de procesos de **Electron** (15 fotogramas 720p) | {_fmt_stat(ram_electron_mb, 'MB')} | "
            f"Renderizado en {_fmt_stat(t_electron_scene)} (proceso principal + GPU + renderer) |"
        )


if __name__ == "__main__":
    main()
