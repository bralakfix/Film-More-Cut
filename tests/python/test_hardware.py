"""Pruebas de detección de hardware y clasificación de perfil de equipo (ADR-0017, Tarea A7)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vedit_engine import hardware


def test_real_pc_hardware_detection():
    """Verifica que `detect_hardware()` funciona en este equipo real y devuelve una estructura completa y serializable."""
    info = hardware.detect_hardware()
    # Debe poder serializarse a JSON sin errores
    raw_json = json.dumps(info, ensure_ascii=False)
    assert len(raw_json) > 50

    cpu = info["cpu"]
    assert isinstance(cpu["name"], str) and len(cpu["name"]) > 0
    assert isinstance(cpu["cores"], int) and cpu["cores"] >= 1
    assert isinstance(cpu["threads"], int) and cpu["threads"] >= cpu["cores"]
    for feat in ("avx", "avx2", "fma"):
        assert cpu[feat] in (True, False, "unknown")

    ram = info["ram"]
    assert isinstance(ram["total_gb"], float) and ram["total_gb"] > 0
    assert isinstance(ram["available_gb"], float) and ram["available_gb"] > 0

    storage = info["storage"]
    assert isinstance(storage["total_gb"], float) and storage["total_gb"] > 0
    assert isinstance(storage["free_gb"], float) and storage["free_gb"] >= 0

    prof = hardware.classify(info)
    assert prof in ("basico", "medio", "alto")
    assert info["profile"] == str(prof)
    assert len(prof.reasons) >= 1
    assert isinstance(prof.reason, str) and len(prof.reason) > 0


@pytest.mark.parametrize(
    ("threads", "ram_gb", "gpus", "avx2", "expected_tier", "expected_cpu_ai", "expected_reason_substr"),
    [
        # 1. Equipo de 2 hilos, 4 GB RAM, integrada Intel HD 520, sin AVX2
        (
            2,
            4.0,
            [{"vendor": "intel", "model": "Intel(R) HD Graphics 520", "vram_total_mb": 128}],
            False,
            "basico",
            False,
            "menos de 8 hilos lógicos (2 hilos detectados)",
        ),
        # 2. Equipo base ADR-0017: 4 hilos, 8 GB RAM, integrada Intel UHD 620, con AVX2
        (
            4,
            8.0,
            [{"vendor": "intel", "model": "Intel(R) UHD Graphics 620", "vram_total_mb": 1024}],
            True,
            "basico",
            True,
            "menos de 8 hilos lógicos (4 hilos detectados)",
        ),
        # 3. Equipo de 4 hilos pero con 16 GB RAM y GPU dedicada: sigue siendo básico por tener < 8 hilos
        (
            4,
            16.0,
            [{"vendor": "nvidia", "model": "NVIDIA GeForce GTX 1660 SUPER", "vram_total_mb": 6144}],
            True,
            "basico",
            True,
            "menos de 8 hilos lógicos (4 hilos detectados)",
        ),
        # 4. Equipo de 12 hilos y 16 GB RAM pero SIN GPU dedicada (APU AMD Radeon Vega 8 integrada)
        (
            12,
            16.0,
            [{"vendor": "amd", "model": "AMD Radeon(TM) Vega 8 Graphics", "vram_total_mb": 2048}],
            True,
            "basico",
            True,
            "sin GPU dedicada",
        ),
        # 5. Equipo de 12 hilos y GPU dedicada de 8 GB pero con 8 GB de RAM (< 12 GB)
        (
            12,
            8.0,
            [{"vendor": "amd", "model": "AMD Radeon RX 6600", "vram_total_mb": 8192}],
            True,
            "basico",
            True,
            "menos de 12 GB de RAM",
        ),
        # 6. Equipo medio: 8 hilos, 12 GB RAM y GPU dedicada de 4 GB (GTX 1650)
        (
            8,
            12.0,
            [{"vendor": "nvidia", "model": "NVIDIA GeForce GTX 1650", "vram_total_mb": 4096}],
            True,
            "medio",
            True,
            "< 6 GB requeridos para perfil alto",
        ),
        # 7. Equipo medio: 12 hilos, 12 GB RAM y GPU dedicada de 8 GB (no llega a 16 GB de RAM)
        (
            12,
            12.0,
            [{"vendor": "amd", "model": "AMD Radeon RX 6600", "vram_total_mb": 8192}],
            True,
            "medio",
            True,
            "RAM por debajo de 16 GB",
        ),
        # 8. Equipo alto (como el PC de desarrollo: 12 hilos, 15,9 GiB reportados por Windows para 16 GB, GTX 1080 8 GB)
        (
            12,
            15.9,
            [{"vendor": "nvidia", "model": "NVIDIA GeForce GTX 1080", "vram_total_mb": 8192}],
            True,
            "alto",
            True,
            "GPU dedicada NVIDIA GeForce GTX 1080 con 8192 MB de VRAM (≥ 6 GB)",
        ),
        # 9. Equipo de 12 hilos con GPU dedicada pero sin AVX2: clasifica perfil y marca cpu_ai_available = False
        (
            12,
            16.0,
            [{"vendor": "nvidia", "model": "NVIDIA GeForce RTX 3060", "vram_total_mb": 12288}],
            False,
            "alto",
            False,
            "El procesador no soporta instrucciones AVX2",
        ),
    ],
)
def test_classify_simulated_profiles(
    threads: int,
    ram_gb: float,
    gpus: list[dict],
    avx2: bool,
    expected_tier: str,
    expected_cpu_ai: bool,
    expected_reason_substr: str,
):
    sim_info = {
        "cpu": {
            "name": "CPU Simulada",
            "cores": max(1, threads // 2),
            "threads": threads,
            "avx": avx2,
            "avx2": avx2,
            "fma": avx2,
        },
        "ram": {"total_gb": ram_gb, "available_gb": round(ram_gb * 0.6, 1)},
        "gpus": gpus,
        "storage": {"path": "D:\\", "total_gb": 500.0, "free_gb": 120.0},
    }
    res = hardware.classify(sim_info)
    assert res == expected_tier
    assert res.tier == expected_tier
    assert res.cpu_ai_available is expected_cpu_ai
    assert expected_reason_substr in res.reason
    if not expected_cpu_ai:
        assert res.cpu_ai_reason is not None and "AVX2" in res.cpu_ai_reason


def test_gpu_vendor_and_dedicated_detection_across_nvidia_amd_intel():
    """Comprueba que tarjetas dedicadas e integradas de NVIDIA, AMD e Intel se distinguen correctamente."""
    # NVIDIA dedicada
    assert hardware.is_dedicated_gpu("nvidia", "NVIDIA GeForce GTX 1080", 8192) is True
    assert hardware.is_dedicated_gpu("nvidia", "NVIDIA GeForce RTX 4060 Laptop GPU", 8192) is True

    # AMD integrada frente a dedicada
    assert hardware.is_dedicated_gpu("amd", "AMD Radeon(TM) Graphics", 512) is False
    assert hardware.is_dedicated_gpu("amd", "AMD Radeon Vega 8 Graphics", 2048) is False
    assert hardware.is_dedicated_gpu("amd", "AMD Radeon 780M", 2048) is False
    assert hardware.is_dedicated_gpu("amd", "AMD Radeon RX 6600 XT", 8192) is True
    assert hardware.is_dedicated_gpu("amd", "AMD Radeon RX 580 2048SP", 8192) is True

    # Intel integrada frente a Intel Arc dedicada
    assert hardware.is_dedicated_gpu("intel", "Intel(R) UHD Graphics 630", 128) is False
    assert hardware.is_dedicated_gpu("intel", "Intel(R) Iris(R) Xe Graphics", 1024) is False
    assert hardware.is_dedicated_gpu("intel", "Intel(R) Arc(TM) A770 Graphics", 16384) is True


def test_unknown_fallbacks_when_probes_fail(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Si una sonda del sistema falla o no puede detectar un dato, devuelve `'unknown'` sin lanzar excepción."""
    monkeypatch.setattr(hardware.psutil, "cpu_count", lambda logical=True: None)

    def _boom_vm():
        raise RuntimeError("sin acceso a memoria virtual")

    def _boom_disk(_path):
        raise OSError("disco inaccesible")

    monkeypatch.setattr(hardware.psutil, "virtual_memory", _boom_vm)
    monkeypatch.setattr(hardware.shutil, "disk_usage", _boom_disk)
    monkeypatch.setattr(
        hardware,
        "detect_cpu_features",
        lambda: {"avx": "unknown", "avx2": "unknown", "fma": "unknown"},
    )
    monkeypatch.setattr(hardware, "detect_gpus", lambda: [])

    info = hardware.detect_hardware(data_dir=tmp_path / "no_existe")
    assert info["cpu"]["cores"] == "unknown"
    assert info["cpu"]["threads"] == "unknown"
    assert info["cpu"]["avx"] == "unknown"
    assert info["cpu"]["avx2"] == "unknown"
    assert info["cpu"]["fma"] == "unknown"
    assert info["ram"]["total_gb"] == "unknown"
    assert info["ram"]["available_gb"] == "unknown"
    assert info["storage"]["total_gb"] == "unknown"
    assert info["storage"]["free_gb"] == "unknown"
    assert info["gpus"] == []

    # Al faltar datos críticos, clasifica como básico de forma segura y desactiva IA por CPU
    assert info["profile"] == "basico"
    assert info["cpu_ai_available"] is False
    assert "desconocido" in info["reason"]
