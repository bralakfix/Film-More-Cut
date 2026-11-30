"""Mide las funciones con modelo de la Fase 9b (alimenta docs/RENDIMIENTO.md).

Uso:  .\\.venv\\Scripts\\python.exe scripts\\bench_phase9b.py
- Caras (YuNet): detección sobre `moving.mp4` generado (cara dibujada, 1280×720) y coste por fotograma a 640 px.
- Ruido (DeepFilterNet3): voz sintética con ruido blanco a 10, 5 y 0 dB de relación señal/ruido, contra el filtro afftdn de la
  Fase 5: suelo de ruido en los silencios, cercanía de la voz a la limpia (con el retardo alineado) y WER de Whisper small.
- Diarización: conversación de tres voces sintéticas; velocidad y acierto.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
sys.path.insert(0, str(ROOT / "tests" / "python"))

import numpy as np  # noqa: E402
import test_phase9b_diarization as D  # noqa: E402
import test_phase9b_faces as FC  # noqa: E402
import tts  # noqa: E402

from vedit_ai import denoise, diarization, vision  # noqa: E402
from vedit_ai.asr import engine  # noqa: E402
from vedit_ai.vision import faces  # noqa: E402
from vedit_engine.media import ffmpeg  # noqa: E402

RATE = 16000


def bench_faces(tmp: Path) -> None:
    path = FC.encode(tmp / "moving.mp4", FC.scene_moving, 6)
    size = faces.analysis_size(FC.W, FC.H)
    t0 = time.perf_counter()
    frames = list(vision.read_frames(path, 0.0, 6, Fraction(1), Fraction(faces.SAMPLE_FPS), size, fps_round="up"))
    t_read = time.perf_counter() - t0
    detector = faces.make_detector(FC.MODEL, size)
    t0 = time.perf_counter()
    for f in frames:
        faces.detect_frame(detector, f)
    t_det = time.perf_counter() - t0
    errors = []
    result = faces.find_faces(iter(frames), FC.MODEL, len(frames))
    for i, s in enumerate(result.people[0].samples):
        if s is not None:
            errors.append(abs(s.cx - FC.x_of(i / faces.SAMPLE_FPS)))
    print(f"Caras · {size[0]}×{size[1]} · {len(frames)} muestras (5 por segundo)")
    print(
        f"  leer los fotogramas {t_read:.2f} s · detectar {t_det / len(frames) * 1000:.1f} ms por muestra ({len(frames) / t_det:.0f} muestras/s)"
    )
    print(
        f"  error de posición: media {np.mean(errors) * 100:.2f} % · máximo {np.max(errors) * 100:.2f} % del ancho · vista en {result.people[0].seen}/{len(frames)} muestras"
    )


def readf(path: Path) -> np.ndarray:
    raw = subprocess.run(
        [
            str(ffmpeg.find_ffmpeg().ffmpeg),
            "-v",
            "error",
            "-i",
            str(path),
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-f",
            "s16le",
            "-",
        ],
        capture_output=True,
    ).stdout
    return np.frombuffer(raw, "<i2").astype(float) / 32768


def db(x: np.ndarray) -> float:
    return float(20 * np.log10(np.sqrt(np.mean(x**2)) + 1e-12))


def bench_denoise(tmp: Path) -> None:
    exe = ROOT / "models/denoise/deepfilternet3-0.5.6/deep-filter-0.5.6-x86_64-pc-windows-msvc.exe"
    model = ROOT / "models/whisper/whisper-small"
    clean = tts.speak(tts.TEXT_ES, tmp / "clean.wav")
    x_clean = readf(clean)
    mask = np.zeros(len(x_clean), bool)
    for a, b in tts.speech_spans(clean):
        mask[int(a * RATE) : int(b * RATE)] = True
    quiet = ~mask
    quiet[: RATE // 10] = False
    seconds = len(x_clean) / RATE
    print(f"Ruido · voz sintética de {seconds:.1f} s con ruido blanco")
    print(
        f"  {'SNR':>6} {'filtro':<14}{'suelo en silencios':>20}{'voz/error':>11}{'retardo':>9}{'WER':>6}{'tiempo':>8}"
    )
    for snr in (10, 5, 0):
        noisy = tts.add_noise(clean, tmp / f"noisy_{snr}.wav", snr)
        dfn = tmp / f"dfn_{snr}.wav"
        t0 = time.perf_counter()
        denoise.denoise_media(exe, noisy, dfn, 1)
        t_dfn = time.perf_counter() - t0
        aff = tmp / f"aff_{snr}.wav"
        t0 = time.perf_counter()
        subprocess.run(
            [
                str(ffmpeg.find_ffmpeg().ffmpeg),
                "-v",
                "error",
                "-y",
                "-i",
                str(noisy),
                "-af",
                "afftdn=nr=20:nf=-35,atrim=start=0.0249375,asetpts=PTS-STARTPTS",
                str(aff),
            ],
            check=True,
        )
        t_aff = time.perf_counter() - t0
        for name, p, t in (("sin filtrar", noisy, 0.0), ("afftdn 20 dB", aff, t_aff), ("DeepFilterNet3", dfn, t_dfn)):
            x = readf(p)
            n = min(len(x), len(x_clean))
            seg = slice(0, min(n, RATE * 10))
            lag = max(
                range(-1600, 1601),
                key=lambda L: float(
                    np.dot(x_clean[max(0, -L) : seg.stop - max(0, L)], x[max(0, L) : seg.stop - max(0, -L)])
                ),
            )
            xa = np.roll(x, -lag)[:n]
            q, v = quiet[:n], mask[:n]
            ratio = db(x_clean[:n][v]) - db(xa[v] - x_clean[:n][v])
            r = engine.transcribe(
                model_dir=model,
                ffmpeg=ffmpeg.find_ffmpeg().ffmpeg,
                media_path=p,
                temp_dir=tmp / "asr",
                profile="es-MX",
                device="cpu",
            )
            text = r.get("text") or " ".join(s["text"] for s in r["segments"])
            print(
                f"  {snr:>4} dB {name:<14}{db(xa[q]):>17.1f} dB{ratio:>8.1f} dB{lag / 16:>6.1f} ms{tts.wer(tts.TEXT_ES, text):>6.2f}{(f'{t / seconds:.2f}×' if t else '—'):>8}"
            )
    print(
        "  (tiempo = segundos de proceso por segundo de audio; voz/error = voz limpia frente a lo que difiere de ella)"
    )


def bench_diarization(tmp: Path) -> None:
    audio, truth = D.build_conversation(tmp)
    seconds = len(audio) / RATE
    model = ROOT / "models/diarization/diarization-pyannote3-campplus"
    t0 = time.perf_counter()
    turns = diarization.diarize(model, audio)
    dt = time.perf_counter() - t0
    print(f"Diarización · conversación de {seconds:.1f} s con 3 voces ({len(truth)} intervenciones)")
    print(
        f"  {dt:.2f} s ({seconds / dt:.1f}× el tiempo real) · {len({t.speaker for t in turns})} hablantes · {len(turns)} turnos · acierto {D.accuracy(turns, truth) * 100:.1f} %"
    )
    for kind, lines in (("Sabina + Zira (dos voces femeninas)", [D.LINES[0], D.LINES[3], D.LINES[2], D.LINES[3]]),):
        a, tr = D.build_conversation(tmp / "z", lines)
        t = diarization.diarize(model, a)
        print(f"  {kind}: {len({x.speaker for x in t})} hablantes detectados, acierto {D.accuracy(t, tr) * 100:.1f} %")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="bench9b-", dir=ROOT / "temp") as d:
        tmp = Path(d)
        bench_faces(tmp)
        print()
        bench_denoise(tmp)
        print()
        bench_diarization(tmp)


if __name__ == "__main__":
    main()
