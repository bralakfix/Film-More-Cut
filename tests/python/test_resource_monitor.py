"""Indicador de recursos: muestreo en segundo plano (CPU, RAM, VRAM y disco) y endpoint /api/system/usage."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.resource_monitor import ResourceMonitor
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

GPU = [{"name": "GTX de prueba", "driver": "1", "vram_total_mb": 8192, "vram_used_mb": 2048}]


def test_muestra_completa_con_gpu(tmp_path):
    mon = ResourceMonitor(tmp_path, gpus=lambda: GPU)
    s = mon.sample_once(include_slow=True)
    assert 0 <= s["cpu"]["percent"] <= 100
    assert s["cpu"]["threads"] >= 1
    assert 0 < s["ram"]["percent"] <= 100
    assert 0 < s["ram"]["used_gb"] <= s["ram"]["total_gb"]
    assert s["vram"] == {"percent": 25.0, "used_mb": 2048, "total_mb": 8192, "name": "GTX de prueba"}
    assert 0 <= s["disk"]["percent"] <= 100 and s["disk"]["free_gb"] <= s["disk"]["total_gb"]


def test_sin_gpu_la_vram_es_none_y_no_cero(tmp_path):
    assert ResourceMonitor(tmp_path, gpus=lambda: []).sample_once(include_slow=True)["vram"] is None


def test_nvidia_smi_que_falla_no_rompe_la_muestra(tmp_path):
    def boom():
        raise TimeoutError("nvidia-smi colgado")

    s = ResourceMonitor(tmp_path, gpus=boom).sample_once(include_slow=True)
    assert s["vram"] is None and s["cpu"] is not None


def test_la_vram_solo_se_lee_en_las_muestras_lentas(tmp_path):
    calls = []
    mon = ResourceMonitor(tmp_path, gpus=lambda: calls.append(1) or GPU)
    assert "vram" not in mon.sample_once(include_slow=False)
    assert calls == []


def test_el_hilo_publica_una_muestra_y_se_para(tmp_path):
    mon = ResourceMonitor(tmp_path, gpus=lambda: GPU)
    mon.snapshot()  # la primera lectura arranca el hilo
    assert mon._thread is not None and mon._thread.is_alive()
    deadline = time.monotonic() + 5
    while not mon.snapshot()["ready"] and time.monotonic() < deadline:
        time.sleep(0.05)
    snap = mon.snapshot()
    assert snap["ready"] is True
    assert snap["vram"]["total_mb"] == 8192  # la primera muestra incluye la VRAM
    mon.stop()
    assert not mon._thread.is_alive()


def test_endpoint_usage_responde_sin_esperar(tmp_path):
    app = create_app(
        Settings(token="t", data_dir=tmp_path, models_dir=tmp_path / "models"),
        registry=CapabilityRegistry(),
    )
    with TestClient(app) as c:
        started = time.monotonic()
        r = c.get("/api/system/usage", headers={TOKEN_HEADER: "t"})
        assert r.status_code == 200
        assert time.monotonic() - started < 1.0  # devuelve la muestra en caché, no espera a nvidia-smi
        body = r.json()
        assert set(body) >= {"ready", "cpu", "ram", "vram", "disk", "at"}
        assert c.get("/api/system/usage").status_code == 401  # sin token, como el resto de la API
