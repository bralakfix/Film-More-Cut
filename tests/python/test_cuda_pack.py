"""Paquete NVIDIA aparte del instalador (ADR-0017, tarea C6).

El instalador base ya no lleva las DLL de CUDA (site-packages/nvidia, ~2 GB). Con una GPU NVIDIA se descargan desde
«Modelos de IA» como tres ruedas oficiales de PyPI que se verifican por SHA-256 y se descomprimen en
<modelos>/gpu/nvidia-cuda12-libs. Sin ellas la transcripción va por CPU.

Aquí se prueba con ruedas pequeñas servidas por un servidor HTTP local (sin red externa) y con el entorno de desarrollo
ocultado (sus DLL de site-packages no cuentan)."""

import hashlib
import json
import sys
from pathlib import Path

import pytest
from test_models import Handler, _make_zip, server  # noqa: F401 - `server` es un fixture

from vedit_ai.asr import cuda
from vedit_ai.models import ModelManager
from vedit_core.errors import VeditError

ROOT = Path(__file__).resolve().parents[2]
WHEELS = {
    "nvidia_cublas_cu12-1-py3-none-win_amd64.whl": {
        "nvidia/cublas/bin/cublas64_12.dll": b"MZ" * 40,
        "nvidia/cublas/bin/cublasLt64_12.dll": b"MZ" * 41,
        "nvidia_cublas_cu12-1.dist-info/METADATA": b"Name: nvidia-cublas-cu12",
    },
    "nvidia_cudnn_cu12-1-py3-none-win_amd64.whl": {"nvidia/cudnn/bin/cudnn64_9.dll": b"MZ" * 42},
    "nvidia_cuda_nvrtc_cu12-1-py3-none-win_amd64.whl": {"nvidia/cuda_nvrtc/bin/nvrtc64_120_0.dll": b"MZ" * 43},
}


@pytest.fixture
def no_dev_nvidia(monkeypatch):
    """Como en la app instalada: no hay site-packages/nvidia."""
    real = cuda.importlib.util.find_spec
    monkeypatch.setattr(cuda.importlib.util, "find_spec", lambda name, *a: None if name == "nvidia" else real(name, *a))


def _pack_manager(tmp_path: Path, base: str) -> ModelManager:
    real = json.loads((ROOT / "config" / "models.json").read_text(encoding="utf-8"))
    entry = next(m for m in real["models"] if m["id"] == cuda.PACK_ID)
    files = []
    for name, content in WHEELS.items():
        data = _make_zip(content)
        Handler.served[name] = data
        files.append({"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "extract": True})
    # La misma entrada del catálogo real (tipo, id, rutas a verificar), con ruedas de prueba.
    test_entry = {**entry, "files": files, "download_bytes": sum(f["size"] for f in files)}
    reg = tmp_path / "models.json"
    reg.write_text(json.dumps({"schema_version": 1, "models": [test_entry]}), encoding="utf-8")
    return ModelManager(reg, tmp_path / "models", url_for=lambda m, f: f"{base}/{f['name']}")


@pytest.mark.skipif(sys.platform != "win32", reason="DLL de Windows")
def test_the_pack_installs_where_the_transcription_looks_for_it(tmp_path, server, no_dev_nvidia):  # noqa: F811
    mgr = _pack_manager(tmp_path, server)
    models_dir = tmp_path / "models"
    assert not cuda.cuda_libs_ready(models_dir) and cuda.nvidia_bin_dirs(models_dir) == []
    m = mgr.model(cuda.PACK_ID)
    assert mgr.download(cuda.PACK_ID, accept_license=True, accept_bytes=m["download_bytes"])["state"] == "installed"
    assert mgr.install_dir(cuda.PACK_ID) == models_dir / "gpu" / cuda.PACK_ID
    assert not list(mgr.install_dir(cuda.PACK_ID).glob("*.whl"))  # las ruedas verificadas no se conservan
    assert cuda.cuda_libs_ready(models_dir)
    dirs = cuda.nvidia_bin_dirs(models_dir)
    assert {d.parent.name for d in dirs} == {"cublas", "cudnn", "cuda_nvrtc"}
    # Sin cuDNN no basta: la GPU no se ofrece.
    (models_dir / "gpu" / cuda.PACK_ID / "nvidia" / "cudnn" / "bin" / "cudnn64_9.dll").unlink()
    assert not cuda.cuda_libs_ready(models_dir) and mgr.status(cuda.PACK_ID)["state"] == "corrupt"


def test_a_wheel_with_unsafe_paths_is_rejected(tmp_path, server, no_dev_nvidia):  # noqa: F811
    WHEELS_BAD = {"nvidia_cublas_cu12-1-py3-none-win_amd64.whl": {"../fuera.dll": b"x"}}
    data = _make_zip(WHEELS_BAD["nvidia_cublas_cu12-1-py3-none-win_amd64.whl"])
    Handler.served["bad.whl"] = data
    reg = tmp_path / "bad.json"
    entry = {"id": "p", "kind": "gpu", "name": "p", "license": "x", "devices": ["gpu"],
             "source": {"type": "url", "revision": "1"}, "download_bytes": len(data),
             "files": [{"name": "bad.whl", "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "extract": True}]}  # fmt: skip
    reg.write_text(json.dumps({"schema_version": 1, "models": [entry]}), encoding="utf-8")
    mgr = ModelManager(reg, tmp_path / "m", url_for=lambda m, f: f"{server}/{f['name']}")
    with pytest.raises(VeditError) as exc:
        mgr.download("p", accept_license=True, accept_bytes=len(data))
    assert exc.value.code == "models.unsafe_archive" and not (tmp_path / "fuera.dll").exists()


def test_without_the_libraries_transcription_goes_to_the_cpu_and_says_why(tmp_path, no_dev_nvidia, monkeypatch):
    from vedit_backend.subtitles import SubtitleService

    svc = SubtitleService.__new__(SubtitleService)
    svc.models = type("M", (), {"models_dir": tmp_path / "models"})()
    monkeypatch.setattr(svc, "gpu_info", lambda: {"name": "GTX 1080", "vram_total_mb": 8192, "vram_free_mb": 8000})
    dev, why = svc.choose_device({"devices": ["gpu", "cpu"], "est_vram_mb": 1000})
    assert dev == "cpu" and "bibliotecas de NVIDIA" in why
    with pytest.raises(VeditError) as exc:
        svc.choose_device({"devices": ["gpu", "cpu"]}, "cuda")  # pedir la GPU a mano tampoco la usa a ciegas
    assert exc.value.code == "asr.no_cuda_libs" and "Modelos de IA" in exc.value.user_message


def test_the_installer_leaves_the_nvidia_libraries_out():
    import importlib.util

    spec = importlib.util.spec_from_file_location("stage_installer", ROOT / "scripts" / "stage_installer.py")
    stage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stage)
    for name in ("nvidia", "nvidia_cublas_cu12-12.9.2.10.dist-info", "nvidia_cudnn_cu12-9.27.0.42.dist-info"):
        assert stage.skipped(name), name
    for name in ("ctranslate2", "ctranslate2-4.8.3.dist-info", "faster_whisper", "numpy", "psutil"):
        assert not stage.skipped(name), name
