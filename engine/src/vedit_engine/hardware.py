"""Detección de hardware y clasificación del perfil del equipo (ADR-0017, Tarea A7).

Detecta sin dependencias nuevas:
- CPU: nombre del procesador, núcleos físicos y lógicos (hilos) e instrucciones AVX, AVX2 y FMA.
- RAM: total y disponible (GB y MB).
- GPU: fabricante (`nvidia`, `amd`, `intel` o `unknown`), modelo, VRAM total/usada (MB) y si es dedicada o integrada.
- Almacenamiento: espacio total y libre (GB) en la carpeta de datos del proyecto.
- Clasificación automática en `"basico"`, `"medio"` o `"alto"` según los umbrales de ADR-0017, junto con los motivos
  legibles en español y la disponibilidad de IA por CPU (requiere AVX2).

Si algún dato no se puede consultar en el sistema operativo actual, se devuelve `"unknown"` en lugar de lanzar error.
"""

from __future__ import annotations

import csv
import ctypes
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Literal

import psutil

from vedit_core.paths import get_paths

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_DISPLAY_CLASS_GUID = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"

# Umbrales de ADR-0017 (con margen de 0,5 GB para la RAM reservada por BIOS/Windows en módulos de 12 y 16 GB).
MIN_THREADS_MEDIO_ALTO = 8
MIN_RAM_GB_MEDIO = 11.5  # Módulos de 12 GB reportan ~11,8–12,0 GiB utilizables en Windows
MIN_RAM_GB_ALTO = 15.5  # Módulos de 16 GB reportan ~15,8–16,0 GiB utilizables en Windows
MIN_VRAM_MB_ALTO = 5800  # Tarjetas de 6 GB reportan 6144 MB (o ~5900+ MB según reserva del controlador)

ProfileTier = Literal["basico", "medio", "alto"]
UnknownOrBool = bool | Literal["unknown"]
UnknownOrInt = int | Literal["unknown"]
UnknownOrFloat = float | Literal["unknown"]

_VIRTUAL_GPU_KEYWORDS = (
    "microsoft basic",
    "basic display",
    "basic render",
    "hyper-v",
    "parsec",
    "remote desktop",
    "rdpdd",
    "indirect display",
    "vmware",
    "virtualbox",
    "citrix",
    "luminon",
)

_INTEGRATED_INTEL_KEYWORDS = (
    "uhd graphics",
    "hd graphics",
    "iris",
    "raptor lake",
    "alder lake",
    "tiger lake",
    "ice lake",
    "coffee lake",
    "kaby lake",
    "skylake",
)

_INTEGRATED_AMD_PATTERNS = re.compile(
    r"\b("
    r"radeon\(tm\)\s+graphics|"
    r"amd\s+radeon\s+graphics|"
    r"vega\s*(3|6|7|8|9|10|11)|"
    r"radeon\s+(610m|660m|680m|740m|760m|780m|880m|890m)|"
    r"radeon\s+r[2345]\s+graphics"
    r")\b",
    re.IGNORECASE,
)


class HardwareProfile(str):
    """Cadena `"basico" | "medio" | "alto"` compatible con `str` que además expone `.reason`, `.reasons` y `.cpu_ai_available`."""

    reason: str
    reasons: list[str]
    cpu_ai_available: bool
    cpu_ai_reason: str | None

    def __new__(
        cls,
        tier: ProfileTier,
        reasons: list[str] | None = None,
        cpu_ai_available: bool = True,
        cpu_ai_reason: str | None = None,
    ) -> HardwareProfile:
        obj = super().__new__(cls, tier)
        reason_list = list(reasons or [])
        obj.reasons = reason_list
        obj.reason = "; ".join(reason_list) if reason_list else tier
        obj.cpu_ai_available = cpu_ai_available
        obj.cpu_ai_reason = cpu_ai_reason
        return obj

    @property
    def tier(self) -> ProfileTier:
        return str(self)  # type: ignore[return-value]

    def to_dict(self) -> dict:
        return {
            "profile": str(self),
            "reason": self.reason,
            "reasons": list(self.reasons),
            "cpu_ai_available": self.cpu_ai_available,
            "cpu_ai_reason": self.cpu_ai_reason,
        }


def _cpu_brand_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\Description\System\CentralProcessor\0",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if isinstance(val, str) and val.strip():
                    return val.strip()
        except Exception:
            pass
    try:
        proc = platform.processor()
        if proc and proc.strip():
            return proc.strip()
    except Exception:
        pass
    return "unknown"


def detect_cpu_features() -> dict[str, UnknownOrBool]:
    """Detecta soporte de instrucciones AVX, AVX2 y FMA sin dependencias externas nuevas."""
    avx: UnknownOrBool = "unknown"
    avx2: UnknownOrBool = "unknown"
    fma: UnknownOrBool = "unknown"

    # 1. Consulta instantánea a la tabla CPUID interna de NumPy (ya incluido en el motor).
    for mod_name in ("numpy._core._multiarray_umath", "numpy.core._multiarray_umath"):
        try:
            mod = __import__(mod_name, fromlist=["__cpu_features__"])
            feats = getattr(mod, "__cpu_features__", None)
            if isinstance(feats, dict):
                if isinstance(feats.get("AVX"), bool):
                    avx = feats["AVX"]
                if isinstance(feats.get("AVX2"), bool):
                    avx2 = feats["AVX2"]
                if isinstance(feats.get("FMA3"), bool) or isinstance(feats.get("FMA4"), bool):
                    fma = bool(feats.get("FMA3") or feats.get("FMA4"))
                break
        except Exception:
            continue

    # 2. Respaldo en Windows mediante kernel32.IsProcessorFeaturePresent (PF_AVX=39, PF_AVX2=40).
    if sys.platform == "win32" and (avx == "unknown" or avx2 == "unknown"):
        try:
            k32 = ctypes.windll.kernel32
            if avx == "unknown":
                avx = bool(k32.IsProcessorFeaturePresent(39))
            if avx2 == "unknown":
                avx2 = bool(k32.IsProcessorFeaturePresent(40))
        except Exception:
            pass

    # 3. Respaldo en Linux mediante /proc/cpuinfo.
    if sys.platform.startswith("linux") and "unknown" in (avx, avx2, fma):
        try:
            cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").lower()
            flags_match = re.search(r"^flags\s*:\s*(.+)$", cpuinfo, re.MULTILINE)
            if flags_match:
                flags = set(flags_match.group(1).split())
                if avx == "unknown":
                    avx = "avx" in flags
                if avx2 == "unknown":
                    avx2 = "avx2" in flags
                if fma == "unknown":
                    fma = "fma" in flags or "fma4" in flags
        except Exception:
            pass

    return {"avx": avx, "avx2": avx2, "fma": fma}


def detect_cpu() -> dict:
    """Devuelve núcleos físicos, hilos lógicos e instrucciones SIMD del procesador."""
    try:
        phys = psutil.cpu_count(logical=False)
        cores: UnknownOrInt = int(phys) if phys is not None and phys > 0 else "unknown"
    except Exception:
        cores = "unknown"

    try:
        logi = psutil.cpu_count(logical=True)
        threads: UnknownOrInt = int(logi) if logi is not None and logi > 0 else "unknown"
    except Exception:
        threads = "unknown"

    feats = detect_cpu_features()
    return {
        "name": _cpu_brand_name(),
        "cores": cores,
        "physical_cores": cores,
        "threads": threads,
        "logical_threads": threads,
        "avx": feats["avx"],
        "avx2": feats["avx2"],
        "fma": feats["fma"],
        "features": feats,
    }


def detect_ram() -> dict:
    """Devuelve la RAM total y libre en GB y MB."""
    try:
        vm = psutil.virtual_memory()
        total_gb: UnknownOrFloat = round(vm.total / 2**30, 1)
        available_gb: UnknownOrFloat = round(vm.available / 2**30, 1)
        total_mb: UnknownOrInt = int(vm.total // 2**20)
        available_mb: UnknownOrInt = int(vm.available // 2**20)
    except Exception:
        total_gb = "unknown"
        available_gb = "unknown"
        total_mb = "unknown"
        available_mb = "unknown"

    return {
        "total_gb": total_gb,
        "available_gb": available_gb,
        "free_gb": available_gb,
        "total_mb": total_mb,
        "available_mb": available_mb,
    }


def _normalize_vendor(raw_text: str) -> Literal["nvidia", "amd", "intel", "unknown"]:
    low = raw_text.lower()
    if "ven_10de" in low or "nvidia" in low or "geforce" in low or "quadro" in low or "rtx" in low or "gtx" in low:
        return "nvidia"
    if (
        "ven_1002" in low
        or "ven_1022" in low
        or "amd" in low
        or "advanced micro devices" in low
        or "radeon" in low
        or "firepro" in low
    ):
        return "amd"
    if (
        "ven_8086" in low
        or "intel" in low
        or "iris" in low
        or "uhd graphics" in low
        or "hd graphics" in low
        or "arc" in low
    ):
        return "intel"
    return "unknown"


def is_dedicated_gpu(
    vendor: str,
    model: str,
    vram_total_mb: UnknownOrInt,
) -> bool:
    """Determina si una GPU es dedicada (discreta) o integrada a partir de su fabricante, modelo y VRAM."""
    v = vendor.lower()
    m = model.lower()
    if any(k in m for k in _VIRTUAL_GPU_KEYWORDS):
        return False
    vram = vram_total_mb if isinstance(vram_total_mb, int) else 0

    if v == "nvidia":
        if "tegra" in m:
            return False
        return vram >= 1024 or vram_total_mb == "unknown"

    if v == "intel":
        if any(k in m for k in _INTEGRATED_INTEL_KEYWORDS):
            return False
        # Intel Arc serie A/B/Pro discreta (al menos 4 GB de VRAM dedicada)
        if "arc" in m and vram >= 3800:
            return True
        return False

    if v == "amd":
        if _INTEGRATED_AMD_PATTERNS.search(m):
            return False
        if any(tag in m for tag in ("rx ", "radeon pro", "radeon vii", "firepro", "r9 ", "r7 ")):
            return vram >= 2000 or vram_total_mb == "unknown"
        return vram >= 3072

    return vram >= 4096


def _parse_reg_vram_mb(raw: object) -> UnknownOrInt:
    if isinstance(raw, int):
        # En algunos controladores MemorySize viene con signo si supera 2 GB
        val = raw & 0xFFFFFFFFFFFFFFFF
        mb = int(val // 2**20)
        return mb if mb > 0 else "unknown"
    if isinstance(raw, bytes) and len(raw) in (4, 8):
        val = int.from_bytes(raw, byteorder="little", signed=False)
        mb = int(val // 2**20)
        return mb if mb > 0 else "unknown"
    return "unknown"


def _windows_registry_gpus() -> list[dict]:
    if sys.platform != "win32":
        return []
    out: list[dict] = []
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _DISPLAY_CLASS_GUID) as base:
            for i in range(32):
                try:
                    sub_name = f"{i:04d}"
                    with winreg.OpenKey(base, sub_name) as sub:
                        desc = ""
                        for field in ("DriverDesc", "HardwareInformation.AdapterString"):
                            try:
                                v, _ = winreg.QueryValueEx(sub, field)
                                if isinstance(v, str) and v.strip():
                                    desc = v.strip()
                                    break
                            except OSError:
                                continue
                        if not desc or any(k in desc.lower() for k in _VIRTUAL_GPU_KEYWORDS):
                            continue

                        prov = ""
                        try:
                            pv, _ = winreg.QueryValueEx(sub, "ProviderName")
                            if isinstance(pv, str):
                                prov = pv.strip()
                        except OSError:
                            pass

                        dev_id = ""
                        try:
                            mv, _ = winreg.QueryValueEx(sub, "MatchingDeviceId")
                            if isinstance(mv, str):
                                dev_id = mv.strip()
                        except OSError:
                            pass

                        driver: str = "unknown"
                        try:
                            dv, _ = winreg.QueryValueEx(sub, "DriverVersion")
                            if isinstance(dv, str) and dv.strip():
                                driver = dv.strip()
                        except OSError:
                            pass

                        vram_mb: UnknownOrInt = "unknown"
                        for mem_key in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw_mem, _ = winreg.QueryValueEx(sub, mem_key)
                                parsed = _parse_reg_vram_mb(raw_mem)
                                if parsed != "unknown":
                                    vram_mb = parsed
                                    break
                            except OSError:
                                continue

                        vendor = _normalize_vendor(f"{dev_id} {prov} {desc}")
                        out.append(
                            {
                                "vendor": vendor,
                                "model": desc,
                                "name": desc,
                                "vram_total_mb": vram_mb,
                                "vram_used_mb": "unknown",
                                "driver": driver,
                                "dedicated": is_dedicated_gpu(vendor, desc, vram_mb),
                            }
                        )
                except OSError:
                    continue
    except Exception:
        return []
    return out


def _nvidia_smi_gpus() -> list[dict]:
    if os.environ.get("CUDA_VISIBLE_DEVICES") in ("-1", "none", "void"):
        return []
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        res = subprocess.run(
            [exe, "--query-gpu=name,driver_version,memory.total,memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=_NO_WINDOW,
        )
        if res.returncode != 0:
            return []
        gpus: list[dict] = []
        for row in csv.reader(io.StringIO(res.stdout)):
            if len(row) >= 4:
                name, drv, total_s, used_s = (c.strip() for c in row[:4])
                try:
                    total_mb: UnknownOrInt = int(float(total_s))
                except ValueError:
                    total_mb = "unknown"
                try:
                    used_mb: UnknownOrInt = int(float(used_s))
                except ValueError:
                    used_mb = "unknown"
                gpus.append(
                    {
                        "vendor": "nvidia",
                        "model": name,
                        "name": name,
                        "driver": drv or "unknown",
                        "vram_total_mb": total_mb,
                        "vram_used_mb": used_mb,
                        "dedicated": is_dedicated_gpu("nvidia", name, total_mb),
                    }
                )
        return gpus
    except Exception:
        return []


def _wmi_fallback_gpus() -> list[dict]:
    if sys.platform != "win32":
        return []
    pwsh = shutil.which("powershell")
    if not pwsh:
        return []
    try:
        cmd = (
            "Get-CimInstance Win32_VideoController | "
            "Select-Object Name,AdapterCompatibility,DriverVersion,AdapterRAM | ConvertTo-Json -Compress"
        )
        res = subprocess.run(
            [pwsh, "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=_NO_WINDOW,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        raw = json.loads(res.stdout)
        rows = raw if isinstance(raw, list) else [raw]
        out: list[dict] = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            name = str(r.get("Name") or "").strip()
            if not name or any(k in name.lower() for k in _VIRTUAL_GPU_KEYWORDS):
                continue
            compat = str(r.get("AdapterCompatibility") or "").strip()
            drv = str(r.get("DriverVersion") or "").strip() or "unknown"
            ram_raw = r.get("AdapterRAM")
            vram_mb: UnknownOrInt = int(ram_raw // 2**20) if isinstance(ram_raw, int) and ram_raw > 0 else "unknown"
            vendor = _normalize_vendor(f"{compat} {name}")
            out.append(
                {
                    "vendor": vendor,
                    "model": name,
                    "name": name,
                    "driver": drv,
                    "vram_total_mb": vram_mb,
                    "vram_used_mb": "unknown",
                    "dedicated": is_dedicated_gpu(vendor, name, vram_mb),
                }
            )
        return out
    except Exception:
        return []


def detect_gpus() -> list[dict]:
    """Detecta las GPUs instaladas (NVIDIA, AMD e Intel) sin dependencias nuevas."""
    hide_nvidia = os.environ.get("CUDA_VISIBLE_DEVICES") in ("-1", "none", "void")
    reg_gpus = _windows_registry_gpus()
    if hide_nvidia:
        reg_gpus = [g for g in reg_gpus if g.get("vendor") != "nvidia"]

    nv_gpus = _nvidia_smi_gpus()

    if not reg_gpus and not nv_gpus:
        wmi_gpus = _wmi_fallback_gpus()
        if hide_nvidia:
            wmi_gpus = [g for g in wmi_gpus if g.get("vendor") != "nvidia"]
        return wmi_gpus

    # Fusionar información en vivo de nvidia-smi con las tarjetas del registro (sin duplicar).
    merged: list[dict] = []
    used_nv_indices: set[int] = set()
    for g in reg_gpus:
        if g["vendor"] == "nvidia":
            match_idx = None
            for idx, nv in enumerate(nv_gpus):
                if idx not in used_nv_indices and (
                    nv["model"].lower() in g["model"].lower() or g["model"].lower() in nv["model"].lower()
                ):
                    match_idx = idx
                    break
            if match_idx is not None:
                used_nv_indices.add(match_idx)
                nv = nv_gpus[match_idx]
                merged.append(
                    {
                        **g,
                        "model": nv["model"],
                        "name": nv["name"],
                        "driver": nv["driver"] if nv["driver"] != "unknown" else g["driver"],
                        "vram_total_mb": nv["vram_total_mb"]
                        if nv["vram_total_mb"] != "unknown"
                        else g["vram_total_mb"],
                        "vram_used_mb": nv["vram_used_mb"],
                        "dedicated": nv["dedicated"],
                    }
                )
                continue
        merged.append(g)

    for idx, nv in enumerate(nv_gpus):
        if idx not in used_nv_indices:
            merged.append(nv)

    return merged


def detect_storage(data_dir: Path | None = None) -> dict:
    """Devuelve el espacio total y libre (GB) de la carpeta de datos del proyecto."""
    try:
        target = Path(data_dir) if data_dir is not None else get_paths().root
        target_check = target if target.exists() else target.parent
        usage = shutil.disk_usage(target_check)
        total_gb: UnknownOrFloat = round(usage.total / 2**30, 1)
        free_gb: UnknownOrFloat = round(usage.free / 2**30, 1)
    except Exception:
        target = Path(data_dir) if data_dir is not None else Path(".")
        total_gb = "unknown"
        free_gb = "unknown"
    return {
        "path": str(target),
        "total_gb": total_gb,
        "free_gb": free_gb,
    }


def _extract_threads(info: dict) -> UnknownOrInt:
    cpu = info.get("cpu") if isinstance(info.get("cpu"), dict) else info
    for key in ("threads", "logical_threads", "cores", "physical_cores"):
        val = cpu.get(key) if isinstance(cpu, dict) else None
        if isinstance(val, int) and not isinstance(val, bool) and val > 0:
            return val
    return "unknown"


def _extract_ram_gb(info: dict) -> UnknownOrFloat:
    ram = info.get("ram") if isinstance(info.get("ram"), dict) else info
    val = ram.get("total_gb") if isinstance(ram, dict) else None
    if isinstance(val, int | float) and not isinstance(val, bool) and val > 0:
        return float(val)
    return "unknown"


def _extract_avx2(info: dict) -> UnknownOrBool:
    cpu = info.get("cpu") if isinstance(info.get("cpu"), dict) else info
    if isinstance(cpu, dict):
        if isinstance(cpu.get("avx2"), bool):
            return cpu["avx2"]
        feats = cpu.get("features")
        if isinstance(feats, dict) and isinstance(feats.get("avx2"), bool):
            return feats["avx2"]
    if isinstance(info.get("avx2"), bool):
        return info["avx2"]
    return "unknown"


def _dedicated_gpus_from_info(info: dict) -> list[dict]:
    gpus = info.get("gpus")
    if not isinstance(gpus, list):
        return []
    dedicated: list[dict] = []
    for g in gpus:
        if not isinstance(g, dict):
            continue
        vendor = str(g.get("vendor") or _normalize_vendor(str(g.get("model") or g.get("name") or "")))
        model = str(g.get("model") or g.get("name") or "GPU")
        vram = g.get("vram_total_mb")
        vram_norm: UnknownOrInt = (
            int(vram) if isinstance(vram, int | float) and not isinstance(vram, bool) else "unknown"
        )
        is_ded = g["dedicated"] if isinstance(g.get("dedicated"), bool) else is_dedicated_gpu(vendor, model, vram_norm)
        if is_ded:
            dedicated.append({**g, "vendor": vendor, "model": model, "vram_total_mb": vram_norm, "dedicated": True})
    return dedicated


def classify(info: dict) -> HardwareProfile:
    """Clasifica el equipo en `'basico' | 'medio' | 'alto'` según los umbrales de ADR-0017 y explica los motivos.

    Umbrales de ADR-0017:
    - **básico**: menos de 8 hilos lógicos, O menos de 12 GB de RAM (< 11,5 GiB utilizables), O sin GPU dedicada.
    - **alto**: 8 o más hilos lógicos, 16 GB o más de RAM (≥ 15,5 GiB utilizables) Y GPU dedicada con ≥ 6 GB de VRAM.
    - **medio**: el resto (≥ 8 hilos, ≥ 12 GB de RAM y GPU dedicada, sin alcanzar el umbral de «alto»).

    Sin AVX2, la IA por CPU se marca como no disponible (`cpu_ai_available = False`) y se incluye el motivo.
    """
    threads = _extract_threads(info)
    ram_gb = _extract_ram_gb(info)
    avx2 = _extract_avx2(info)
    dedicated_gpus = _dedicated_gpus_from_info(info)

    cpu_ai_available = avx2 is True
    cpu_ai_reason: str | None = None
    if avx2 is False:
        cpu_ai_reason = "El procesador no soporta instrucciones AVX2: la IA por CPU no está disponible."
    elif avx2 == "unknown":
        cpu_ai_reason = (
            "No se pudo verificar el soporte de AVX2 del procesador: la IA por CPU queda desactivada por seguridad."
        )

    basic_reasons: list[str] = []
    if threads == "unknown":
        basic_reasons.append("número de hilos lógicos desconocido (se asume perfil básico por seguridad)")
    elif threads < MIN_THREADS_MEDIO_ALTO:
        basic_reasons.append(f"menos de 8 hilos lógicos ({threads} hilos detectados)")

    if ram_gb == "unknown":
        basic_reasons.append("cantidad de memoria RAM desconocida (se asume perfil básico por seguridad)")
    elif ram_gb < MIN_RAM_GB_MEDIO:
        basic_reasons.append(f"menos de 12 GB de RAM ({ram_gb:.1f} GB detectados)")

    if not dedicated_gpus:
        all_gpus = info.get("gpus") if isinstance(info.get("gpus"), list) else []
        if all_gpus:
            names = ", ".join(str(g.get("model") or g.get("name") or "GPU") for g in all_gpus if isinstance(g, dict))
            basic_reasons.append(f"sin GPU dedicada (solo gráfica integrada: {names})")
        else:
            basic_reasons.append("sin GPU dedicada detectada")

    if basic_reasons:
        if cpu_ai_reason:
            basic_reasons.append(cpu_ai_reason)
        return HardwareProfile("basico", basic_reasons, cpu_ai_available=cpu_ai_available, cpu_ai_reason=cpu_ai_reason)

    # En este punto: threads >= 8, ram_gb >= 11.5 (12 GB nominales) y hay al menos una GPU dedicada.
    assert isinstance(threads, int) and isinstance(ram_gb, float)
    best_gpu = max(
        dedicated_gpus,
        key=lambda g: g["vram_total_mb"] if isinstance(g.get("vram_total_mb"), int) else 0,
    )
    best_vram = best_gpu.get("vram_total_mb")
    gpu_label = str(best_gpu.get("model") or best_gpu.get("name") or "GPU dedicada")

    if ram_gb >= MIN_RAM_GB_ALTO and isinstance(best_vram, int) and best_vram >= MIN_VRAM_MB_ALTO:
        reasons = [
            f"{threads} hilos lógicos (≥ 8)",
            f"{ram_gb:.1f} GB de RAM (≥ 16 GB nominales)",
            f"GPU dedicada {gpu_label} con {best_vram} MB de VRAM (≥ 6 GB)",
        ]
        if cpu_ai_reason:
            reasons.append(cpu_ai_reason)
        return HardwareProfile("alto", reasons, cpu_ai_available=cpu_ai_available, cpu_ai_reason=cpu_ai_reason)

    medio_reasons = [
        f"{threads} hilos lógicos (≥ 8)",
        f"{ram_gb:.1f} GB de RAM (≥ 12 GB nominales)",
    ]
    if ram_gb < MIN_RAM_GB_ALTO:
        medio_reasons.append(f"RAM por debajo de 16 GB ({ram_gb:.1f} GB)")
    if isinstance(best_vram, int):
        medio_reasons.append(
            f"GPU dedicada {gpu_label} con {best_vram} MB de VRAM"
            + (" (< 6 GB requeridos para perfil alto)" if best_vram < MIN_VRAM_MB_ALTO else "")
        )
    else:
        medio_reasons.append(f"GPU dedicada {gpu_label} con VRAM desconocida")
    if cpu_ai_reason:
        medio_reasons.append(cpu_ai_reason)
    return HardwareProfile("medio", medio_reasons, cpu_ai_available=cpu_ai_available, cpu_ai_reason=cpu_ai_reason)


def detect_hardware(data_dir: Path | None = None) -> dict:
    """Detecta el hardware del equipo actual y devuelve el diccionario completo con su clasificación ADR-0017."""
    cpu = detect_cpu()
    ram = detect_ram()
    gpus = detect_gpus()
    storage = detect_storage(data_dir)
    info = {
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "cpu": cpu,
        "ram": ram,
        "gpus": gpus,
        "storage": storage,
    }
    prof = classify(info)
    info["profile"] = str(prof)
    info["reason"] = prof.reason
    info["reasons"] = list(prof.reasons)
    info["cpu_ai_available"] = prof.cpu_ai_available
    info["cpu_ai_reason"] = prof.cpu_ai_reason
    return info
