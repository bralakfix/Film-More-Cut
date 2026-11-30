"""Perfil del equipo y ajustes automáticos (ADR-0017, tarea C5): en un equipo básico una sola tarea pesada a la vez,
proxys de 360p y modelos de IA ligeros por defecto; medio y alto, como siempre; y el usuario puede fijarlo a mano."""

import threading
import time

import pytest
from fastapi.testclient import TestClient

from vedit_backend import hardware_service
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.jobs.queue import JobQueue, JobType
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.media import derived

TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}

BASIC_PC = {"profile": "basico", "reason": "menos de 8 hilos lógicos (4 hilos detectados)", "reasons": [],
            "cpu": {"threads": 4}, "ram": {"total_gb": 7.9}, "gpus": [], "cpu_ai_available": True, "cpu_ai_reason": None}  # fmt: skip


# ---- Cola: el cupo de tareas pesadas cambia sin perder trabajos ----------------------------------------------------------


def _holder(gate: threading.Event, running: list):
    def run(ctx, params):
        running.append(params["n"])
        gate.wait(10)
        return {}

    return run


def _wait_for(cond, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, "no ocurrió a tiempo"
        time.sleep(0.02)


def test_with_one_heavy_slot_heavy_jobs_run_one_at_a_time_and_whole_cpu_requests_still_run(tmp_path):
    gate, running = threading.Event(), []
    q = JobQueue(tmp_path / "jobs.db", {"heavy": JobType(_holder(gate, running))}, capacity={"cpu_heavy": 1})
    try:
        a = q.submit("heavy", {"n": 1}, resources={"cpu_heavy": 2})  # «toda la CPU» en un equipo con un hueco: cabe
        b = q.submit("heavy", {"n": 2}, resources={"cpu_heavy": 1})
        _wait_for(lambda: running == [1])
        time.sleep(0.3)
        assert running == [1] and q.get(b["id"])["status"] == "queued"
        # Pasar a dos huecos (p. ej. el usuario elige «medio») deja entrar al segundo sin esperar al primero.
        q.set_capacity("cpu_heavy", 2)
        _wait_for(lambda: running == [1, 2])
        gate.set()
        _wait_for(lambda: all(q.get(j["id"])["status"] == "done" for j in (a, b)))
        assert q._in_use["cpu_heavy"] == 0  # se libera lo mismo que se reservó
    finally:
        gate.set()
        q.shutdown()


def test_lowering_the_slots_while_jobs_run_frees_exactly_what_they_took(tmp_path):
    gate, running = threading.Event(), []
    q = JobQueue(tmp_path / "jobs.db", {"heavy": JobType(_holder(gate, running))})
    try:
        job = q.submit("heavy", {"n": 1}, resources={"cpu_heavy": 2})
        _wait_for(lambda: running == [1])
        q.set_capacity("cpu_heavy", 1)
        gate.set()
        _wait_for(lambda: q.get(job["id"])["status"] == "done")
        assert q._in_use["cpu_heavy"] == 0
    finally:
        gate.set()
        q.shutdown()


# ---- Proxys ---------------------------------------------------------------------------------------------------------------


def test_the_proxy_height_is_part_of_its_cache_key():
    assert derived.proxy_params("libx264")["height"] == 540
    assert derived.proxy_params("libx264", 360)["height"] == 360  # otra altura, otro proxy (no se reutiliza el de 540p)


# ---- Servicio y API -------------------------------------------------------------------------------------------------------


@pytest.fixture
def app_client(tmp_path, monkeypatch):
    monkeypatch.setattr(hardware_service.hardware, "detect_hardware", lambda data_dir=None: dict(BASIC_PC))
    monkeypatch.setattr(hardware_service, "_detected", None)  # sin la detección real de otra prueba
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def test_a_basic_pc_gets_one_heavy_slot_360p_proxies_and_light_ai(app_client):
    ws = app_client.app.state.workspace
    _wait_for(lambda: ws.hardware.profile() == "basico")
    _wait_for(lambda: ws.queue._capacity["cpu_heavy"] == 1)
    status = app_client.get("/api/hardware", headers=H).json()
    assert status["choice"] == "auto" and status["profile"] == "basico"
    assert status["tuning"] == {"heavy_jobs": 1, "proxy_height": 360, "light_ai": True}
    assert status["detected"]["reason"].startswith("menos de 8 hilos")
    media = {"kind": "video", "fingerprint": "f" * 16}
    key_basic, _ = ws._derived_key("proxy", media)
    # Elegido a mano: «alto» vuelve a los valores de siempre al momento, y «automático» deshace la elección.
    r = app_client.put("/api/hardware", json={"profile": "alto"}, headers=H).json()
    assert (r["choice"], r["profile"], r["tuning"]["heavy_jobs"]) == ("alto", "alto", 2)
    assert ws.queue._capacity["cpu_heavy"] == 2 and ws._derived_key("proxy", media)[0] != key_basic
    assert app_client.put("/api/hardware", json={"profile": "auto"}, headers=H).json()["profile"] == "basico"
    assert ws.queue._capacity["cpu_heavy"] == 1
    bad = app_client.put("/api/hardware", json={"profile": "turbo"}, headers=H)
    assert bad.status_code == 400 and bad.json()["code"] == "hardware.bad_profile"


def test_on_a_basic_pc_the_light_models_are_preferred_even_with_a_gpu(app_client, monkeypatch):
    ws = app_client.app.state.workspace
    _wait_for(lambda: ws.hardware.profile() == "basico")
    speech = ws.speech
    monkeypatch.setattr(speech, "gpu_info", lambda: {"name": "GTX 1050", "vram_total_mb": 2048, "vram_free_mb": 1800})
    monkeypatch.setattr(
        speech.models, "installed_ids", lambda kind: {"asr": ["whisper-large-v3-turbo", "whisper-small"],
                                                      "llm": ["qwen3-8b-q4km", "qwen3-4b-q4km"]}[kind]  # fmt: skip
    )
    assert (speech.active_asr(), speech.active_llm()) == ("whisper-small", "qwen3-4b-q4km")
    ws.hardware.set_choice("alto")
    assert (speech.active_asr(), speech.active_llm()) == ("whisper-large-v3-turbo", "qwen3-8b-q4km")
