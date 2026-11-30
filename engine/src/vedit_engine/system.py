"""Información del equipo: CPU, RAM, GPU NVIDIA y almacenamiento del proyecto."""

from __future__ import annotations

import csv
import io
import platform
import shutil
import subprocess
import sys

import psutil

from vedit_core.paths import get_paths

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
LOW_DISK_GB = 20
VRAM_MARGIN_MB = 768


def process_memory_mb() -> float:
    """Memoria RSS (MB) ocupada actualmente por este proceso."""
    return round(psutil.Process().memory_info().rss / 2**20, 1)


def check_vram_budget(
    required_mb: int,
    gpus: list[dict] | None = None,
    margin_mb: int = VRAM_MARGIN_MB,
) -> dict:
    """Evalúa si hay VRAM libre suficiente (dejando `margin_mb` de reserva para el sistema y el visor WebGL)
    para cargar un modelo que requiere `required_mb`. Si no cabe o no hay GPU, recomienda usar CPU."""
    gpu_list = nvidia_gpus() if gpus is None else gpus
    if required_mb <= 0:
        total_mb = int(gpu_list[0]["vram_total_mb"]) if gpu_list else 0
        used_mb = int(gpu_list[0]["vram_used_mb"]) if gpu_list else 0
        free_mb = max(0, total_mb - used_mb)
        return {
            "device": "cpu",
            "fits": True,
            "required_mb": 0,
            "free_mb": free_mb,
            "usable_mb": max(0, free_mb - margin_mb),
            "total_mb": total_mb,
            "warning": None,
        }
    if not gpu_list:
        return {
            "device": "cpu",
            "fits": False,
            "required_mb": required_mb,
            "free_mb": 0,
            "usable_mb": 0,
            "total_mb": 0,
            "warning": "Sin GPU NVIDIA disponible: se ejecutará en CPU.",
        }
    gpu = gpu_list[0]
    total_mb = int(gpu["vram_total_mb"])
    used_mb = int(gpu["vram_used_mb"])
    free_mb = max(0, total_mb - used_mb)
    usable_mb = max(0, free_mb - margin_mb)
    fits = usable_mb >= required_mb
    warning = (
        None
        if fits
        else (
            f"VRAM libre insuficiente ({free_mb} MB libres; se recomiendan {required_mb + margin_mb} MB "
            f"con {margin_mb} MB de margen): se usará CPU o cierra programas que usen la GPU."
        )
    )
    return {
        "device": "gpu" if fits else "cpu",
        "fits": fits,
        "required_mb": required_mb,
        "free_mb": free_mb,
        "usable_mb": usable_mb,
        "total_mb": total_mb,
        "warning": warning,
    }


def nvidia_gpus() -> list[dict]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    result = subprocess.run(
        [exe, "--query-gpu=name,driver_version,memory.total,memory.used", "--format=csv,noheader,nounits"],
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=_NO_WINDOW,
    )
    if result.returncode != 0:
        return []
    gpus = []
    for row in csv.reader(io.StringIO(result.stdout)):
        if len(row) >= 4:
            name, driver, total, used = (c.strip() for c in row[:4])
            gpus.append({"name": name, "driver": driver, "vram_total_mb": int(total), "vram_used_mb": int(used)})
    return gpus


def system_info() -> dict:
    vm = psutil.virtual_memory()
    root = get_paths().root
    disk = shutil.disk_usage(root)
    return {
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "python": platform.python_version(),
        "cpu": {
            "name": platform.processor(),
            "cores": psutil.cpu_count(logical=False),
            "threads": psutil.cpu_count(logical=True),
        },
        "ram": {
            "total_gb": round(vm.total / 2**30, 1),
            "available_gb": round(vm.available / 2**30, 1),
            "process_rss_mb": process_memory_mb(),
        },
        "gpus": nvidia_gpus(),
        "storage": {
            "root": str(root),
            "total_gb": round(disk.total / 2**30, 1),
            "free_gb": round(disk.free / 2**30, 1),
            "low": disk.free / 2**30 < LOW_DISK_GB,
        },
    }
