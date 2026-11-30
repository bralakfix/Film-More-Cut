"""Mide la transcripción real (GPU y CPU, ambos modelos) con ~10 minutos de voz sintética es-MX de texto conocido.

Uso:  .\\.venv\\Scripts\\python.exe scripts\\bench_asr.py [segundos]   (por defecto 600)
Resultados en temp\\bench_asr.json y en pantalla (alimenta docs/RENDIMIENTO.md). Requiere los dos modelos instalados.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

import tts  # noqa: E402

from vedit_ai.asr import engine  # noqa: E402
from vedit_engine.media import ffmpeg  # noqa: E402

CASES = [
    ("whisper-small", "cuda"),
    ("whisper-large-v3-turbo", "cuda"),
    ("whisper-small", "cpu"),
    ("whisper-large-v3-turbo", "cpu"),
]


def build_audio(target_s: float) -> tuple[Path, str]:
    out = ROOT / "tests" / "fixtures" / "generated" / "speech"
    out.mkdir(parents=True, exist_ok=True)
    wav = out / f"speech_{int(target_s)}s.wav"
    block = " ".join(tts.TEXT_ES_LONG)
    text_file = wav.with_suffix(".reftxt")
    if wav.exists() and text_file.exists():
        return wav, text_file.read_text(encoding="utf-8")
    one = tts.speak(block, out / "_block.wav")
    seconds = float(len(tts._read_wav(one)[0]) / tts._read_wav(one)[1])
    repeats = max(1, round(target_s / seconds))
    text = " ".join([block] * repeats)
    tts.speak(text, wav)
    text_file.write_text(text, encoding="utf-8")
    return wav, text


def main() -> None:
    target = float(sys.argv[1]) if len(sys.argv) > 1 else 600.0
    wav, text = build_audio(target)
    audio_s = len(tts._read_wav(wav)[0]) / tts._read_wav(wav)[1]
    print(f"Audio: {audio_s / 60:.1f} min · FFmpeg {ffmpeg.version()}\n")
    print(f"{'modelo':<26}{'disp.':<7}{'carga':>7}{'transc.':>9}{'× tiempo real':>15}{'VRAM +MB':>10}{'WER':>7}")
    rows = []
    for model, device in CASES:
        t0 = time.perf_counter()
        r = engine.transcribe(
            model_dir=ROOT / "models" / "whisper" / model,
            ffmpeg=ffmpeg.find_ffmpeg().ffmpeg,
            media_path=wav,
            temp_dir=ROOT / "temp",
            profile="es-MX",
            device=device,
        )
        total = time.perf_counter() - t0
        st = r["stats"]
        vram = (
            (st["vram_after_mb"] - st["vram_before_mb"])
            if st.get("vram_after_mb") and st.get("vram_before_mb")
            else None
        )
        wer = tts.wer(text, " ".join(s["text"] for s in r["segments"]))
        rows.append(
            {
                "model": model,
                "device": r["engine"]["device"],
                "load_s": st["load_s"],
                "transcribe_s": st["transcribe_s"],
                "realtime_factor": st["realtime_factor"],
                "vram_mb": vram,
                "wer": round(wer, 4),
                "total_s": round(total, 1),
                "audio_s": round(audio_s, 1),
            }
        )
        print(
            f"{model:<26}{r['engine']['device']:<7}{st['load_s']:>6.1f}s{st['transcribe_s']:>8.1f}s{st['realtime_factor']:>14.2f}×"
            f"{vram if vram is not None else '-':>10}{wer:>7.3f}",
            flush=True,
        )
    (ROOT / "temp" / "bench_asr.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
