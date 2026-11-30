"""Reparto de recursos (etapa 13 del plan A–H): límites del usuario encima del perfil, espera por memoria libre en la
cola y GPU reservada (la IA va a la CPU y la RAM)."""

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.hardware_service import DEFAULT_MIN_FREE_RAM_MB
from vedit_backend.jobs.queue import WAITING_MEMORY, JobQueue, JobType
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}
GPU = {"name": "GTX 1080", "vram_total_mb": 8192, "vram_free_mb": 7800}


def _wait_for(cond, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, "no ocurrió a tiempo"
        time.sleep(0.02)


def _holder(gate: threading.Event, running: list):
    def run(ctx, params):
        running.append(params["n"])
        gate.wait(10)
        return {}

    return run


# ---- Cola: espera por memoria -------------------------------------------------------------------------------------------


def test_un_segundo_trabajo_pesado_espera_si_no_hay_ram_libre_y_arranca_al_haberla(tmp_path):
    gate, running, events = threading.Event(), [], []
    q = JobQueue(tmp_path / "jobs.db", {"heavy": JobType(_holder(gate, running))}, listener=events.append)
    free = {"mb": 500}
    q._free_ram_mb = lambda: free["mb"]
    q.set_min_free_ram(1536)
    try:
        a = q.submit("heavy", {"n": 1}, resources={"cpu_heavy": 1}, label="Primero")
        _wait_for(lambda: running == [1])  # nada en marcha: arranca aunque falte RAM (si no, no arrancaría nunca)
        b = q.submit("heavy", {"n": 2}, resources={"cpu_heavy": 1}, label="Segundo")
        _wait_for(lambda: q.get(b["id"])["message"] == WAITING_MEMORY)
        time.sleep(0.3)
        assert running == [1] and q.get(b["id"])["status"] == "queued"
        assert sum(1 for e in events if e["id"] == b["id"] and e["message"] == WAITING_MEMORY) == 1  # un solo aviso
        free["mb"] = 4000  # se libera memoria: entra sin esperar al primero
        _wait_for(lambda: running == [1, 2])
        assert q.get(b["id"])["message"] == "Segundo"  # el aviso se sustituye por su nombre al empezar
        gate.set()
        _wait_for(lambda: all(q.get(j["id"])["status"] == "done" for j in (a, b)))
    finally:
        gate.set()
        q.shutdown()


def test_los_trabajos_ligeros_no_esperan_por_memoria(tmp_path):
    gate, running = threading.Event(), []
    q = JobQueue(tmp_path / "jobs.db", {"t": JobType(_holder(gate, running))})
    q._free_ram_mb = lambda: 10
    q.set_min_free_ram(1536)
    try:
        q.submit("t", {"n": 1}, resources={"cpu_heavy": 1})
        _wait_for(lambda: running == [1])
        q.submit("t", {"n": 2}, resources={"disk_io": 1})  # escribir subtítulos a disco no ocupa memoria de verdad
        _wait_for(lambda: running == [1, 2])
    finally:
        gate.set()
        q.shutdown()


def test_con_la_espera_desactivada_no_se_mira_la_memoria(tmp_path):
    gate, running = threading.Event(), []
    q = JobQueue(tmp_path / "jobs.db", {"t": JobType(_holder(gate, running))})
    q._free_ram_mb = lambda: 0
    q.set_min_free_ram(0)
    try:
        q.submit("t", {"n": 1}, resources={"cpu_heavy": 1})
        q.submit("t", {"n": 2}, resources={"gpu": 1})
        _wait_for(lambda: sorted(running) == [1, 2])
    finally:
        gate.set()
        q.shutdown()


# ---- Límites del usuario por la API -------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    app = create_app(
        Settings(token=TOKEN, data_dir=tmp_path / "data", models_dir=Path(tmp_path / "models")),
        registry=CapabilityRegistry(),
    )
    with TestClient(app) as c:
        yield c


def test_limites_automaticos_por_defecto(client):
    st = client.get("/api/hardware", headers=H).json()
    assert st["limits"] == {"heavy_jobs": None, "gpu_for_ai": True, "ai_threads": None, "min_free_ram_mb": None}
    assert st["limits_range"]["heavy_jobs"] == [1, 4]
    assert st["limits_range"]["default_min_free_ram_mb"] == DEFAULT_MIN_FREE_RAM_MB
    ws = client.app.state.workspace
    assert ws.hardware.gpu_for_ai() is True and ws.hardware.ai_threads() == 0


def test_fijar_los_limites_cambia_la_cola_y_se_puede_volver_a_automatico(client):
    ws = client.app.state.workspace
    r = client.put("/api/hardware/limits", headers=H,
                   json={"heavy_jobs": 4, "gpu_for_ai": False, "ai_threads": 2, "min_free_ram_mb": 2048})  # fmt: skip
    assert r.status_code == 200
    body = r.json()
    assert body["limits"] == {"heavy_jobs": 4, "gpu_for_ai": False, "ai_threads": 2, "min_free_ram_mb": 2048}
    assert body["tuning"]["heavy_jobs"] == 4
    assert ws.queue._capacity["cpu_heavy"] == 4 and ws.queue._min_free_ram_mb == 2048
    # Solo cambia lo enviado; null vuelve al valor del perfil.
    body = client.put("/api/hardware/limits", headers=H, json={"heavy_jobs": None, "gpu_for_ai": None}).json()
    assert body["limits"]["heavy_jobs"] is None and body["limits"]["gpu_for_ai"] is True
    assert body["limits"]["ai_threads"] == 2  # no se tocó
    assert ws.queue._capacity["cpu_heavy"] == ws.hardware.tuning()["heavy_jobs"]


@pytest.mark.parametrize(
    "bad", [{"heavy_jobs": 0}, {"heavy_jobs": 5}, {"ai_threads": 0}, {"ai_threads": 100000}, {"min_free_ram_mb": -1}]
)
def test_limites_fuera_de_rango_se_rechazan_con_un_mensaje(client, bad):
    r = client.put("/api/hardware/limits", headers=H, json=bad)
    assert r.status_code == 400
    assert r.json()["code"] == "hardware.bad_limit"
    assert client.get("/api/hardware", headers=H).json()["limits"]["heavy_jobs"] is None  # nada a medias


# ---- GPU reservada: la IA va a la CPU ------------------------------------------------------------------------------------


def test_con_la_gpu_reservada_whisper_en_automatico_va_a_la_cpu_y_lo_dice(client, monkeypatch):
    ws = client.app.state.workspace
    svc = ws.speech
    monkeypatch.setattr(svc, "gpu_info", lambda: GPU)
    monkeypatch.setattr("vedit_backend.subtitles.cuda_libs_ready", lambda _d: True)
    model = {"devices": ["gpu", "cpu"], "est_vram_mb": 1000}
    assert svc.choose_device(model)[0] == "cuda"
    ws.hardware.set_limits({"gpu_for_ai": False})
    dev, why = svc.choose_device(model)
    assert dev == "cpu" and "reservada" in why
    assert svc.choose_device(model, "cuda")[0] == "cuda"  # elegirla a mano para un trabajo sigue funcionando


def test_con_la_gpu_reservada_el_modelo_de_lenguaje_va_entero_a_la_cpu(client, monkeypatch):
    ws = client.app.state.workspace
    monkeypatch.setattr(ws.speech, "gpu_info", lambda: GPU)
    assert ws.ai._llm_layers({"est_vram_mb": 3000})[0] == 99
    ws.hardware.set_limits({"gpu_for_ai": False})
    layers, why = ws.ai._llm_layers({"est_vram_mb": 3000})
    assert layers == 0 and "reservada" in why


def test_con_la_gpu_reservada_se_prefiere_el_motor_de_llama_sin_cuda(client, monkeypatch, tmp_path):
    speech = client.app.state.workspace.speech
    ids = ["llama-cpp-b11641-cuda12", "llama-cpp-b11641-vulkan"]
    for mid in ids:
        (tmp_path / mid).mkdir(parents=True, exist_ok=True)
        (tmp_path / mid / "llama-server.exe").write_bytes(b"MZ")
    monkeypatch.setattr(speech.models, "installed_ids", lambda kind=None: list(ids) if kind == "runtime" else [])
    monkeypatch.setattr(speech.models, "path", lambda mid: tmp_path / mid)
    monkeypatch.setattr(speech, "gpu_info", lambda: GPU)
    assert speech.llm_runtime_exe().parent.name == "llama-cpp-b11641-cuda12"
    client.app.state.workspace.hardware.set_limits({"gpu_for_ai": False})
    assert speech.llm_runtime_exe().parent.name == "llama-cpp-b11641-vulkan"


def test_los_hilos_elegidos_llegan_a_whisper_y_a_llama(client, monkeypatch):
    ws = client.app.state.workspace
    ws.hardware.set_limits({"ai_threads": 3})
    assert ws.hardware.ai_threads() == 3
    from vedit_ai.llm.runtime import LlamaServer

    cmd = LlamaServer(Path("llama-server.exe"), Path("m.gguf"), threads=ws.hardware.ai_threads() or None).command()
    assert cmd[cmd.index("-t") + 1] == "3"
