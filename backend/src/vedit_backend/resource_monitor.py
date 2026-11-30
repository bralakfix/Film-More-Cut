"""Uso de recursos del equipo para el indicador de la interfaz (CPU, RAM, VRAM y disco).

Un único hilo en segundo plano toma las muestras y guarda la última; el endpoint solo la devuelve. Así la interfaz puede
preguntar cada pocos segundos sin lanzar `nvidia-smi` en cada petición:
- CPU y RAM cada `FAST_S` segundos (psutil, sin procesos externos). La primera lectura de `cpu_percent` se descarta
  porque psutil la devuelve como 0 al no tener un intervalo anterior.
- VRAM cada `SLOW_S` segundos con `nvidia-smi` (lo único que lanza un proceso). Sin GPU NVIDIA, `vram` es None y la
  interfaz muestra «—», no 0.
- Disco: espacio usado y libre de la unidad de datos del editor (no la actividad de lectura y escritura).

El hilo arranca con la primera petición, no al importar el módulo, y se para al cerrar el servicio.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path

import psutil

from vedit_engine import system

log = logging.getLogger(__name__)

FAST_S = 2.0
SLOW_S = 6.0


def _gib(value: float) -> float:
    return round(value / 2**30, 1)


class ResourceMonitor:
    def __init__(self, root: Path, gpus: Callable[[], list[dict]] = system.nvidia_gpus):
        self.root = root
        self._gpus = gpus
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sample: dict = {"ready": False, "cpu": None, "ram": None, "vram": None, "disk": None, "at": None}
        self._last_slow = 0.0

    # ---- Ciclo de vida ----------------------------------------------------------------------------------------------
    def ensure_started(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="resource-monitor", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    # ---- Lectura ------------------------------------------------------------------------------------------------------
    def snapshot(self) -> dict:
        """Última muestra (copia). Mientras no hay ninguna, `ready` es False y los valores son None."""
        self.ensure_started()
        with self._lock:
            return dict(self._sample)

    # ---- Muestreo -----------------------------------------------------------------------------------------------------
    def sample_once(self, include_slow: bool) -> dict:
        """Toma una muestra completa (CPU, RAM y disco; VRAM solo si `include_slow`). Pública para las pruebas."""
        cpu = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        update: dict = {
            "cpu": {"percent": round(cpu, 1), "threads": psutil.cpu_count(logical=True)},
            "ram": {
                "percent": round(vm.percent, 1),
                "used_gb": _gib(vm.total - vm.available),
                "total_gb": _gib(vm.total),
            },
            "disk": self._disk(),
            "at": time.time(),
        }
        if include_slow:
            update["vram"] = self._vram()
        return update

    def _disk(self) -> dict | None:
        try:
            usage = shutil.disk_usage(self.root)
        except OSError:
            return None
        return {
            "percent": round(usage.used / usage.total * 100, 1) if usage.total else 0.0,
            "free_gb": _gib(usage.free),
            "total_gb": _gib(usage.total),
            "path": str(self.root.anchor or self.root),
        }

    def _vram(self) -> dict | None:
        try:
            gpus = self._gpus()
        except Exception:  # noqa: BLE001 - nvidia-smi colgado o ausente: sin dato, no error
            log.debug("No se pudo leer la VRAM", exc_info=True)
            return None
        if not gpus:
            return None
        gpu = gpus[0]
        total = int(gpu["vram_total_mb"])
        used = int(gpu["vram_used_mb"])
        return {
            "percent": round(used / total * 100, 1) if total else 0.0,
            "used_mb": used,
            "total_mb": total,
            "name": gpu.get("name", ""),
        }

    def _run(self) -> None:
        psutil.cpu_percent(interval=None)  # primera lectura: siempre 0, se descarta
        first = True
        while not self._stop.wait(0.3 if first else FAST_S):
            now = time.monotonic()
            include_slow = first or now - self._last_slow >= SLOW_S
            try:
                update = self.sample_once(include_slow)
            except Exception:  # noqa: BLE001 - una muestra fallida no debe matar el hilo
                log.debug("Muestra de recursos fallida", exc_info=True)
                continue
            if include_slow:
                self._last_slow = now
            with self._lock:
                self._sample.update(update)
                self._sample["ready"] = True
            first = False
