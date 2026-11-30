"""Capacidades de IA, detectadas de verdad: librerías instaladas, GPU utilizable por CTranslate2 y modelos instalados."""

from __future__ import annotations

import importlib.util
from collections.abc import Iterable

from vedit_core.capabilities import Capability, CapabilityRegistry
from vedit_core.paths import get_paths

from .models import ModelManager
from .models.manager import USABLE


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _cuda_devices(models_dir) -> tuple[int, str | None]:
    """Número de GPU CUDA que ve CTranslate2 (con las DLL de CUDA del entorno o del paquete descargado) o el motivo
    por el que no se puede usar."""
    try:
        from .asr.cuda import MISSING_REASON, cuda_libs_ready, prepare_cuda_dlls

        prepare_cuda_dlls(models_dir)
        import ctranslate2

        n = ctranslate2.get_cuda_device_count()
        if n and not cuda_libs_ready(models_dir):
            return 0, MISSING_REASON
        return n, None
    except Exception as exc:  # noqa: BLE001 - se informa como motivo, no tumba la detección
        return 0, f"{type(exc).__name__}: {exc}"


def ai_capabilities() -> Iterable[Capability]:
    paths = get_paths()
    manager = ModelManager(paths.config / "models.json", paths.models)
    installed = manager.installed_ids("asr")
    has_lib = _has_module("faster_whisper")

    if not has_lib:
        asr_status, reason = "missing_dependency", "Falta instalar faster-whisper (scripts\\setup.ps1)."
    elif not installed:
        asr_status, reason = (
            "missing_dependency",
            "Falta descargar un modelo de voz (panel de modelos; pide tu autorización).",
        )
    else:
        asr_status, reason = "available", None
    yield Capability(
        "asr.faster_whisper",
        "M06",
        "Transcripción local (faster-whisper)",
        asr_status,
        provides=["asr.transcribe", "asr.word_timestamps", "asr.language_detect"],
        device="any",
        reason=reason,
        details={"installed_models": installed},
    )

    if has_lib:
        n, why = _cuda_devices(paths.models)
        yield Capability(
            "asr.gpu",
            "M06",
            "Transcripción en la GPU (CUDA)",
            "available" if n else "missing_dependency",
            provides=["asr.gpu"],
            requires=["asr.faster_whisper"],
            device="gpu",
            reason=None if n else (why or "CTranslate2 no ve ninguna GPU CUDA; se usará la CPU."),
            details={"cuda_devices": n},
        )

    for m in manager.list():
        st = m["status"]
        ok = st["state"] in USABLE  # una versión anterior completa (`outdated`) sigue funcionando (etapa 9)
        yield Capability(
            f"model.{m['id']}",
            "M08",
            m["name"],
            "available" if ok else "missing_dependency",
            provides=[f"model.{m['id']}"],
            device="gpu" if "gpu" in m["devices"] else "cpu",
            reason=None
            if ok
            else (
                st.get("reason")
                or f"Descarga opcional de {m['download_bytes'] / 1e6:.0f} MB (licencia {m['license']}); "
                "solo se descarga con tu autorización."
            ),
            details={"state": st["state"], "license": m["license"], "download_bytes": m["download_bytes"]},
        )

    runtime_ok = bool(manager.installed_ids("runtime"))
    llms = manager.installed_ids("llm")
    llm_ready = runtime_ok and bool(llms)
    if llm_ready:
        reason = None
    elif runtime_ok:
        reason = "Falta un modelo de lenguaje (descarga autorizada desde el panel de modelos)."
    else:
        reason = "Falta el servidor llama.cpp y un modelo de lenguaje (descarga autorizada desde el panel de modelos)."
    yield Capability(
        "llm.llama_cpp",
        "M08",
        "Modelo de lenguaje local (llama.cpp)",
        "available" if llm_ready else "missing_dependency",
        provides=["llm.chat", "llm.json_schema"],
        device="gpu",
        reason=reason,
        details={"runtime_installed": runtime_ok, "installed_models": llms},
    )
    yield Capability(
        "vad.silero",
        "M07",
        "Detección de voz (Silero VAD)",
        "available" if has_lib else "planned",
        provides=["vad.speech_segments"],
        device="cpu",
        reason=None if has_lib else "Se incluye con faster-whisper.",
    )
    dia_models = manager.installed_ids("diarization")
    dia_lib = _has_module("sherpa_onnx")
    yield Capability(
        "diarization",
        "M06",
        "Identificación de hablantes (sherpa-onnx)",
        "available" if dia_lib and dia_models else "missing_dependency",
        provides=["asr.speakers"],
        device="cpu",
        reason=None
        if dia_lib and dia_models
        else (
            "Falta el motor sherpa-onnx."
            if not dia_lib
            else "Falta descargar el modelo de diarización (panel de modelos)."
        ),
        details={"installed_models": dia_models},
    )
    yield Capability(
        "vision.faces",
        "M04",
        "Detección de caras (YuNet)",
        "available" if manager.installed_ids("vision") else "missing_dependency",
        provides=["vision.face_reframe"],
        device="cpu",
        reason=None if manager.installed_ids("vision") else "Falta descargar el modelo YuNet (panel de modelos).",
    )
    yield Capability(
        "audio.denoise_model",
        "M11",
        "Reducción de ruido por modelo (DeepFilterNet3)",
        "available" if manager.installed_ids("denoise") else "missing_dependency",
        provides=["audio.denoise_model"],
        device="cpu",
        reason=None
        if manager.installed_ids("denoise")
        else "Falta descargar el modelo DeepFilterNet3 (panel de modelos).",
    )


def register(registry: CapabilityRegistry) -> None:
    registry.register("ai", "M08", ai_capabilities)
