"""Trabajador de transcripción: se ejecuta en un SUBPROCESO (python -m vedit_ai.asr.worker spec.json).

Ventajas de aislarlo: cancelar es matar el proceso, la VRAM y la RAM del modelo se liberan al terminar y un
fallo de CUDA no tumba el servicio. Protocolo: una línea JSON por evento en stdout; el resultado, en un archivo.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

SAMPLE_RATE = 16000


def emit(**event) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)


def load_audio(ffmpeg: str, media: str, start: float | None, duration: float | None):
    """Decodifica a mono 16 kHz float32 con FFmpeg (el mismo FFmpeg que el resto de la aplicación)."""
    import numpy as np

    cmd = [ffmpeg, "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    if duration:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-i", media, "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run(cmd, capture_output=True, creationflags=flags, check=False)
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg no pudo extraer el audio: " + proc.stderr.decode("utf-8", "replace")[-300:])
    return np.frombuffer(proc.stdout, dtype=np.float32)


def vram_used_mb() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return int(out.stdout.strip().splitlines()[0])
    except Exception:  # noqa: BLE001 - es una medida opcional
        return None


def main() -> int:
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    from vedit_ai.asr.cuda import cuda_libs_ready, prepare_cuda_dlls

    models_dir = Path(spec["model_dir"]).parents[1]  # <modelos>/whisper/<id>
    prepare_cuda_dlls(models_dir)
    try:
        import ctranslate2
        from faster_whisper import WhisperModel

        device = spec.get("device", "auto")
        if device == "auto":
            gpu = ctranslate2.get_cuda_device_count() > 0 and cuda_libs_ready(models_dir)
            device = "cuda" if gpu else "cpu"
        compute = spec.get("compute_type") or ("int8_float32" if device == "cuda" else "int8")

        emit(event="loading", device=device, compute_type=compute)
        vram_before = vram_used_mb() if device == "cuda" else None
        t0 = time.perf_counter()
        fallback = None
        try:
            model = WhisperModel(
                spec["model_dir"], device=device, compute_type=compute, cpu_threads=spec.get("threads", 0)
            )
        except Exception as exc:  # noqa: BLE001 - CUDA/cuDNN ausentes o sin memoria: se cae a la CPU
            if device != "cuda":
                raise
            fallback = f"La GPU no se pudo usar ({str(exc)[:160]}); se usa la CPU."
            emit(event="fallback", message=fallback)
            device, compute = "cpu", "int8"
            model = WhisperModel(
                spec["model_dir"], device=device, compute_type=compute, cpu_threads=spec.get("threads", 0)
            )
        load_s = time.perf_counter() - t0
        emit(event="loaded", device=device, compute_type=compute, load_s=round(load_s, 2))

        rng = spec.get("range")
        start = rng[0] if rng else 0.0
        audio = load_audio(spec["ffmpeg"], spec["media_path"], start, (rng[1] - rng[0]) if rng else None)
        audio_s = len(audio) / SAMPLE_RATE
        if audio_s <= 0:
            raise RuntimeError("El archivo no contiene audio que transcribir.")

        t1 = time.perf_counter()
        segments, info = model.transcribe(
            audio,
            language=spec.get("language"),
            task="transcribe",
            beam_size=spec.get("beam_size", 5),
            word_timestamps=True,
            vad_filter=spec.get("vad", True),
            vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 200},
            condition_on_previous_text=False,
            initial_prompt=spec.get("prompt"),
            temperature=[0.0, 0.2, 0.4],
            no_speech_threshold=0.6,
            log_prob_threshold=-1.0,
            compression_ratio_threshold=2.4,
            hallucination_silence_threshold=2.0,
        )
        out_segments = []
        for seg in segments:
            words = [
                {
                    "text": w.word.strip(),
                    "start": round(start + w.start, 3),
                    "end": round(start + w.end, 3),
                    "probability": round(float(w.probability), 3),
                }
                for w in (seg.words or [])
                if w.word.strip()
            ]
            out_segments.append(
                {
                    "start": round(start + seg.start, 3),
                    "end": round(start + seg.end, 3),
                    "text": seg.text.strip(),
                    "avg_logprob": round(float(seg.avg_logprob), 3),
                    "no_speech_prob": round(float(seg.no_speech_prob), 3),
                    "compression_ratio": round(float(seg.compression_ratio), 3),
                    "words": words,
                }
            )
            emit(event="progress", t=round(seg.end, 2), total=round(audio_s, 2))
        transcribe_s = time.perf_counter() - t1
        vram_after = vram_used_mb() if device == "cuda" else None

        result = {
            "language": info.language,
            "language_probability": round(float(info.language_probability), 3),
            "duration": round(audio_s, 3),
            "range_start": round(start, 3),
            "segments": out_segments,
            "engine": {
                "name": "faster-whisper",
                "ctranslate2": ctranslate2.__version__,
                "device": device,
                "compute_type": compute,
                "fallback": fallback,
            },
            "stats": {
                "load_s": round(load_s, 2),
                "transcribe_s": round(transcribe_s, 2),
                "audio_s": round(audio_s, 2),
                "realtime_factor": round(audio_s / transcribe_s, 2) if transcribe_s else None,
                "vram_before_mb": vram_before,
                "vram_after_mb": vram_after,
            },
        }
        Path(spec["out"]).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        emit(event="done", out=spec["out"])
        return 0
    except Exception as exc:  # noqa: BLE001 - se informa al proceso padre con un mensaje legible
        emit(event="error", message=f"{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
