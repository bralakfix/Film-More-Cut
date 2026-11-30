"""Localiza las bibliotecas CUDA que usa CTranslate2 (cuBLAS, cuDNN y NVRTC de NVIDIA).

Pueden estar en dos sitios:
- el entorno de desarrollo (`site-packages/nvidia`, paquetes de Python nvidia-*-cu12);
- el paquete NVIDIA que se descarga desde la app (`<modelos>/gpu/nvidia-cuda12-libs/nvidia`, ADR-0017): el instalador
  base ya no las lleva (son 2 GB que no sirven sin una tarjeta NVIDIA).

CTranslate2 las busca por nombre de DLL; en Windows hay que añadir sus carpetas al camino de búsqueda antes de
importarlo. No depende de ningún CUDA instalado en el sistema. Sin ellas, la transcripción va por CPU.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

PACK_ID = "nvidia-cuda12-libs"
PACK_KIND_DIR = "gpu"
# Lo mínimo para que CTranslate2 use la GPU (el resto de cuDNN se carga desde aquí mismo).
REQUIRED_DLLS = ("cublas64_12.dll", "cublasLt64_12.dll", "cudnn64_9.dll")
MISSING_REASON = (
    "Faltan las bibliotecas de NVIDIA para la GPU (cuBLAS y cuDNN): descárgalas en «Modelos de IA» "
    "(«Bibliotecas de NVIDIA para la GPU»). Mientras tanto se usa la CPU."
)


def _bin_dirs(roots: list[Path]) -> list[Path]:
    sub = "bin" if sys.platform == "win32" else "lib"
    found = []
    for root in roots:
        if not root.is_dir():
            continue
        for pkg in sorted(root.iterdir()):
            candidate = pkg / sub
            if candidate.is_dir():
                found.append(candidate)
    return found


def pack_dir(models_dir: Path) -> Path:
    """Carpeta `nvidia` del paquete descargado (exista o no)."""
    return models_dir / PACK_KIND_DIR / PACK_ID / "nvidia"


def nvidia_bin_dirs(models_dir: Path | None = None) -> list[Path]:
    """Carpetas `bin` (Windows) o `lib` (Linux) con las DLL de NVIDIA: las del entorno y las del paquete descargado."""
    roots: list[Path] = []
    spec = importlib.util.find_spec("nvidia")
    if spec is not None and spec.submodule_search_locations:
        roots += [Path(r) for r in spec.submodule_search_locations]
    if models_dir is not None:
        roots.append(pack_dir(models_dir))
    return _bin_dirs(roots)


def cuda_libs_ready(models_dir: Path | None = None) -> bool:
    """Si están las DLL que CTranslate2 necesita para la GPU (solo se mira que existan; no se cargan)."""
    if sys.platform != "win32":
        return bool(nvidia_bin_dirs(models_dir))
    present = {p.name.lower() for d in nvidia_bin_dirs(models_dir) for p in d.iterdir()}
    return all(name.lower() in present for name in REQUIRED_DLLS)


def prepare_cuda_dlls(models_dir: Path | None = None) -> list[str]:
    """Hace visibles las DLL de CUDA para este proceso. Devuelve las carpetas añadidas."""
    added = []
    for d in nvidia_bin_dirs(models_dir):
        if sys.platform == "win32":
            os.add_dll_directory(str(d))
        os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
        added.append(str(d))
    return added
