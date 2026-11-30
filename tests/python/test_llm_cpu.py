"""IA de texto sin NVIDIA (ADR-0017, tarea C8): motor llama.cpp de CPU y Vulkan, Qwen3 1.7B por defecto en equipos sin
GPU NVIDIA o básicos, y sin AVX2 no se intenta por CPU."""

from contextlib import ExitStack
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vedit_ai.llm.translate import translate
from vedit_backend.app import create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_core.paths import get_paths

TOKEN = "t0k3n"
ROOT = Path(__file__).resolve().parents[2]
GPU = {"name": "GTX 1080", "vram_total_mb": 8192, "vram_free_mb": 7800}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    app = create_app(
        Settings(token=TOKEN, data_dir=tmp_path / "data", models_dir=ROOT / "models"), registry=CapabilityRegistry()
    )
    with TestClient(app) as c:
        yield c.app.state.workspace


def _fake_runtimes(monkeypatch, speech, tmp_path, ids):
    for mid in ids:
        (tmp_path / mid).mkdir(parents=True, exist_ok=True)
        (tmp_path / mid / "llama-server.exe").write_bytes(b"MZ")
    monkeypatch.setattr(speech.models, "installed_ids", lambda kind=None: list(ids) if kind == "runtime" else [])
    monkeypatch.setattr(speech.models, "path", lambda mid: tmp_path / mid)


def test_the_runtime_follows_the_graphics_card(ws, monkeypatch, tmp_path):
    speech = ws.speech
    _fake_runtimes(monkeypatch, speech, tmp_path, ["llama-cpp-b11641-cuda12", "llama-cpp-b11641-vulkan"])
    monkeypatch.setattr(speech, "gpu_info", lambda: GPU)
    assert speech.llm_runtime_exe().parent.name == "llama-cpp-b11641-cuda12"
    monkeypatch.setattr(speech, "gpu_info", lambda: None)
    assert speech.llm_runtime_exe().parent.name == "llama-cpp-b11641-vulkan"  # sin NVIDIA no hacen falta sus DLL
    # Con uno solo instalado, ese (el de CUDA también funciona por CPU).
    _fake_runtimes(monkeypatch, speech, tmp_path, ["llama-cpp-b11641-cuda12"])
    assert speech.llm_runtime_exe().parent.name == "llama-cpp-b11641-cuda12"


def test_without_a_strong_nvidia_gpu_the_small_model_comes_first(ws, monkeypatch):
    speech = ws.speech
    all_llm = ["qwen3-8b-q4km", "qwen3-4b-q4km", "qwen3-1.7b-q4km"]
    monkeypatch.setattr(speech.models, "installed_ids", lambda kind=None: all_llm if kind == "llm" else [])
    monkeypatch.setattr(speech, "_get_setting", lambda key: None)
    monkeypatch.setattr(speech, "gpu_info", lambda: None)
    assert speech.active_llm() == "qwen3-1.7b-q4km"
    monkeypatch.setattr(speech, "gpu_info", lambda: GPU)
    ws.hardware.set_choice("alto")
    assert speech.active_llm() == "qwen3-8b-q4km"
    ws.hardware.set_choice("basico")
    assert speech.active_llm() == "qwen3-1.7b-q4km"  # equipo básico, aunque tenga una NVIDIA


class _Ctx:
    def on_process(self, _p):
        pass

    def check(self):
        pass


class _Scaled:
    def progress(self, *_a):
        pass


def test_without_avx2_text_ai_is_not_attempted_on_the_cpu(ws, monkeypatch):
    speech = ws.speech
    monkeypatch.setattr(speech, "active_llm", lambda: "qwen3-1.7b-q4km")
    monkeypatch.setattr(speech, "llm_runtime_exe", lambda: Path("llama-server.exe"))
    monkeypatch.setattr(speech, "gpu_info", lambda: None)
    reason = "El procesador no soporta instrucciones AVX2: la IA por CPU no está disponible."
    monkeypatch.setattr(ws.hardware, "detect", lambda: {"cpu_ai_available": False, "cpu_ai_reason": reason})
    with pytest.raises(VeditError) as exc, ws.ai._open_llm(_Ctx(), _Scaled()):
        pass
    assert exc.value.code == "llm.no_cpu_ai" and "AVX2" in exc.value.user_message


@pytest.mark.integration
@pytest.mark.skipif(
    not (get_paths().models / "runtime" / "llama-cpp-b11641-vulkan" / "llama-server.exe").is_file()
    or not (get_paths().models / "llm" / "qwen3-1.7b-q4km" / "Qwen3-1.7B-Q4_K_M.gguf").is_file(),
    reason="Faltan el motor Vulkan/CPU o Qwen3 1.7B (se descargan desde «Modelos de IA»)",
)
def test_a_pc_without_nvidia_runs_text_ai_on_the_cpu_for_real(ws, monkeypatch):
    """Por el mismo camino que la app: sin GPU NVIDIA elige el motor de CPU y Vulkan y el 1.7B, con 0 capas en la GPU."""
    speech = ws.speech
    monkeypatch.setattr(speech, "gpu_info", lambda: None)
    monkeypatch.setattr(speech, "_get_setting", lambda key: None)
    monkeypatch.setattr(speech.models, "installed_ids", lambda kind=None: {
        "llm": ["qwen3-1.7b-q4km"], "runtime": ["llama-cpp-b11641-vulkan"]}.get(kind, []))  # fmt: skip
    with ExitStack() as stack:
        provider = stack.enter_context(ws.ai._open_llm(_Ctx(), _Scaled()))
        assert provider.server.exe.parent.name == "llama-cpp-b11641-vulkan"
        assert provider.model_id == "qwen3-1.7b-q4km" and provider.server.gpu_layers == 0
        out = translate(provider, [{"segment_id": "1", "text": "Mañana grabamos la entrevista en el estudio."}], "en")
    text = out["translations"]["1"].lower()
    assert "interview" in text and "tomorrow" in text
