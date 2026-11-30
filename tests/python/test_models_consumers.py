"""Etapa 9 del plan A–H, fase 2: los consumidores del gestor de modelos (IA de texto, reducción de ruido por modelo y
detección de caras) abren el archivo de la versión INSTALADA, aunque el catálogo ya traiga otra revisión con otros
nombres de archivo. Sin red, sin modelos reales y sin tocar `models/`."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import vedit_backend.ai_edit as ai_edit
from vedit_ai.models import ModelManager
from vedit_backend.app import create_app
from vedit_backend.diagnostics import run_selftest
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError

# id, tipo, archivo que tenía la versión instalada (rev. "vieja"), archivo que trae el catálogo (rev. "nueva")
MODELS = [
    ("llm-x", "llm", "Modelo-viejo-Q4.gguf", "Modelo-nuevo-Q4.gguf"),
    ("dfn-x", "denoise", "deep-filter-viejo.exe", "deep-filter-nuevo.exe"),
    ("yunet-x", "vision", "caras-viejo.onnx", "caras-nuevo.onnx"),
]


def _outdated_manager(root: Path) -> ModelManager:
    entries = []
    for mid, kind, old, new in MODELS:
        entries.append(
            {
                "id": mid,
                "kind": kind,
                "name": mid,
                "license": "MIT",
                "devices": ["cpu"],
                "source": {"type": "url", "revision": "nueva"},
                "files": [{"name": new, "size": 4, "sha256": "0" * 64}],
                "download_bytes": 4,
            }
        )
        d = root / "models" / kind / mid
        d.mkdir(parents=True)
        (d / old).write_bytes(b"real")
        marker = {"model_id": mid, "revision": "vieja", "files": [{"name": old, "size": 4, "sha256": "1" * 64}]}
        (d / "install.json").write_text(json.dumps(marker), encoding="utf-8")
    reg = root / "catalogo.json"
    reg.write_text(json.dumps({"schema_version": 1, "models": entries}), encoding="utf-8")
    mgr = ModelManager(reg, root / "models")
    assert {mgr.status(mid)["state"] for mid, *_ in MODELS} == {"outdated"}
    return mgr


@pytest.fixture
def ws(tmp_path, monkeypatch):
    app = create_app(
        Settings(token="t", data_dir=tmp_path / "data", models_dir=tmp_path / "vacio"), registry=CapabilityRegistry()
    )
    with TestClient(app) as c:
        w = c.app.state.workspace
        monkeypatch.setattr(w.speech, "models", _outdated_manager(tmp_path / "m"))
        yield w


def _dir(ws, mid, kind) -> Path:
    return ws.speech.models.models_dir / kind / mid


def test_denoise_and_faces_open_the_installed_files(ws):
    mid, exe = ws.audio._dfn()
    assert mid == "dfn-x" and exe == _dir(ws, "dfn-x", "denoise") / "deep-filter-viejo.exe"
    assert ws.vision._yunet() == _dir(ws, "yunet-x", "vision") / "caras-viejo.onnx"


class _Ctx:
    def on_process(self, _p):
        pass

    def check(self):
        pass


class _Scaled:
    def progress(self, *_a):
        pass


def test_text_ai_loads_the_installed_gguf(ws, monkeypatch):
    seen = {}

    class FakeServer:
        def __init__(self, exe, model, **_kw):
            seen["model"] = model

        def start(self, **_kw):
            pass

        def stop(self):
            pass

    monkeypatch.setattr(ai_edit, "LlamaServer", FakeServer)
    monkeypatch.setattr(ws.speech, "active_llm", lambda: "llm-x")
    monkeypatch.setattr(ws.speech, "llm_runtime_exe", lambda: Path("llama-server.exe"))
    monkeypatch.setattr(ws.ai, "_llm_layers", lambda _m: (99, "GPU"))
    with ws.ai._open_llm(_Ctx(), _Scaled()):
        pass
    assert seen["model"] == _dir(ws, "llm-x", "llm") / "Modelo-viejo-Q4.gguf"


# ---- Correcciones tras la revisión de las fases 1 y 2 -----------------------------------------------------------------


def _dfn_dir(ws) -> Path:
    return _dir(ws, "dfn-x", "denoise")


def test_denoise_says_exactly_why_the_model_cannot_be_used(ws):
    """El panel de audio consulta `denoise_model_info()`: nunca debe fallar. Al pedir la limpieza, el error distingue
    no instalado, instalación incompleta, marca inválida y ejecutable ausente."""
    d = _dfn_dir(ws)

    def outcome():
        info = ws.audio.denoise_model_info()  # no lanza en ningún caso
        with pytest.raises(VeditError) as exc:
            ws.audio.start_denoise_model(["clip"])
        return info["installed"], exc.value.code, exc.value.user_message

    # Ejecutable ausente: la versión está completa según su marca, pero su marca no lista ningún .exe.
    (d / "notas.txt").write_bytes(b"real")
    (d / "install.json").write_text(
        json.dumps({"model_id": "dfn-x", "revision": "vieja", "files": [{"name": "notas.txt", "size": 4}]}),
        encoding="utf-8",
    )
    assert ws.speech.models.status("dfn-x")["state"] == "outdated"
    installed, code, msg = outcome()
    assert (installed, code) == (False, "models.file_missing") and "(.exe)" in msg

    # Instalación incompleta: falta un archivo de los que lista su marca.
    (d / "notas.txt").unlink()
    installed, code, msg = outcome()
    assert (installed, code) == (False, "models.incomplete") and "notas.txt" in msg

    # Marca inválida.
    (d / "install.json").write_text("{ esto no es json", encoding="utf-8")
    installed, code, msg = outcome()
    assert (installed, code) == (False, "models.bad_marker") and "marca de instalación está dañada" in msg

    # No instalado: el mensaje de siempre, con tamaño y licencia.
    shutil.rmtree(d)
    installed, code, msg = outcome()
    assert (installed, code) == (False, "models.not_installed") and "DeepFilterNet3" in msg


def test_the_selftest_counts_an_older_version_as_installed(ws, tmp_path):
    result = run_selftest(ws, {"capabilities": []}, tmp_path / "diag", None)
    check = next(c for c in result["checks"] if c["id"] == "models")
    assert check["status"] == "ok", check
    assert check["detail"].startswith("3 modelos instalados, ninguno dañado")
    assert "3 en una versión anterior que sigue funcionando" in check["detail"]
