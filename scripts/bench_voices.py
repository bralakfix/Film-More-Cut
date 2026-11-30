"""Compara modelos de huella de voz (sherpa-onnx) para reconocer a una persona guardada.

Prueba A — voces sintéticas con verdad conocida (Sabina, David, Zira, Maria), limpias y mezcladas con el sonido real de
la partida del usuario (juego, música y otras voces) a 10 y 5 dB de relación señal/ruido. Por voz: huella guardada con 3
frases, se reconocen otras 5 frases.

Prueba B — video real del usuario (la copia de su proyecto): hablantes según la separación de hablantes guardada (hecha con
CAM++, así que favorece a CAM++: se dice en el informe). Huella con turnos de la 1.ª mitad; se reconocen los turnos de la
2.ª mitad.

Medidas: acierto al reconocer (con el mismo umbral prudente que la app: parecido >= 0,60 y 0,10 sobre el siguiente),
acierto «al más parecido» (sin umbral), EER (error igual: falsos sí = falsos no) y milisegundos por tramo de 3 s.
"""

import json
import subprocess
import sys
import time
import zlib
from pathlib import Path

import numpy as np
import sherpa_onnx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
import tts  # noqa: E402

from vedit_engine.media import ffmpeg as ff  # noqa: E402

FF = str(ff.find_ffmpeg().ffmpeg)
RATE = 16000
MODELS = {
    "CAM++ (actual)": ROOT
    / "models/diarization/diarization-pyannote3-campplus/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
    "ResNet34-LM": ROOT / "temp/voice-models/wespeaker_en_voxceleb_resnet34_LM.onnx",
    "ERes2NetV2": ROOT / "temp/voice-models/3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx",
}
VOICES = {
    "Microsoft Sabina Desktop": [
        "Hola a todos, hoy vamos a jugar una partida nueva.",
        "Cuidado con el jefe, tiene mucho daño.",
        "Yo me quedo atrás para curar al equipo.",
        "Vamos por la derecha, ahí hay un cofre.",
        "Ya casi lo tenemos, no se separen.",
        "Qué buena jugada, eso estuvo increíble.",
        "Necesito más pociones antes de entrar.",
        "Al final ganamos, gracias por ver el video.",
    ],
    "Microsoft David Desktop": [
        "Hello everyone, welcome back to the stream.",
        "Watch out, the boss is about to attack.",
        "I will stay behind and heal the team.",
        "Let's go to the right, there is a chest.",
        "We almost have it, do not split up.",
        "That was an amazing play, well done.",
        "I need more potions before we go in.",
        "We won in the end, thanks for watching.",
    ],
    "Microsoft Zira Desktop": [
        "Good evening, today we try a new character.",
        "Be careful, there are enemies behind the wall.",
        "Give me a second, I am changing my gear.",
        "Follow me, I know a shortcut to the castle.",
        "That damage was too much for me.",
        "Nice, we finally beat the second level.",
        "Can someone revive me, please?",
        "See you all in the next episode.",
    ],
    "Microsoft Maria Desktop": [
        "Olá pessoal, hoje vamos jogar juntos.",
        "Cuidado com o chefe, ele bate muito forte.",
        "Eu fico atrás para curar a equipe.",
        "Vamos pela direita, ali tem um baú.",
        "Estamos quase lá, não se separem.",
        "Que jogada linda, foi incrível.",
        "Preciso de mais poções antes de entrar.",
        "No final vencemos, obrigado por assistir.",
    ],
}
ENROLL = 3
THRESHOLD, MARGIN = 0.60, 0.10


def load(path: str, start: float | None = None, length: float | None = None) -> np.ndarray:
    cmd = [FF, "-v", "error"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    if length is not None:
        cmd += ["-t", f"{length:.3f}"]
    cmd += ["-i", path, "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, dtype=np.float32)


def extractor(path: Path):
    return sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(path), num_threads=4)
    )


def embed(ex, chunks: list[np.ndarray]) -> np.ndarray:
    st = ex.create_stream()
    for c in chunks:
        st.accept_waveform(RATE, np.ascontiguousarray(c[: int(8 * RATE)], dtype=np.float32))
    st.input_finished()
    v = np.asarray(ex.compute(st), dtype=np.float32)
    return v / (np.linalg.norm(v) or 1)


def mix(clean: np.ndarray, noise: np.ndarray, snr_db: float, offset: int) -> np.ndarray:
    n = np.resize(noise[offset:], len(clean))
    ps, pn = float(np.mean(clean**2)), float(np.mean(n**2)) or 1e-9
    return (clean + n * np.sqrt(ps / (pn * 10 ** (snr_db / 10)))).astype(np.float32)


def eer(same: list[float], diff: list[float]) -> float:
    best = 1.0
    for t in sorted(set(same + diff)):
        fr = np.mean([s < t for s in same])
        fa = np.mean([d >= t for d in diff])
        best = min(best, max(fr, fa))
    return float(best)


def evaluate(enrolled: dict, tests: list[tuple[str, np.ndarray]]) -> dict:
    names = list(enrolled)
    same, diff, hit_top, hit_safe, wrong_safe = [], [], 0, 0, 0
    for who, v in tests:
        scores = sorted(((float(v @ enrolled[n]), n) for n in names), reverse=True)
        for s, n in scores:
            (same if n == who else diff).append(s)
        hit_top += scores[0][1] == who
        safe = scores[0][0] >= THRESHOLD and scores[0][0] - scores[1][0] >= MARGIN
        hit_safe += safe and scores[0][1] == who
        wrong_safe += safe and scores[0][1] != who
    n = len(tests)
    return {
        "acierto_mas_parecido": round(hit_top / n, 3), "reconocidos_con_seguridad": round(hit_safe / n, 3),
        "nombres_equivocados": round(wrong_safe / n, 3), "eer": round(eer(same, diff), 3),
        "parecido_misma": round(float(np.median(same)), 3), "parecido_distinta": round(float(np.median(diff)), 3), "pruebas": n,
    }  # fmt: skip


def main() -> None:
    project = Path(sys.argv[1])
    diar = json.loads(next((project / "diarization").glob("*.json")).read_text(encoding="utf-8"))
    media = diar.get("media_path") or diar.get("path")
    if not media:
        doc_media = sys.argv[2] if len(sys.argv) > 2 else None
        media = doc_media
    print("medio:", media)
    audio = load(media)
    print(f"audio real: {len(audio) / RATE:.1f} s")

    work = ROOT / "temp" / "voice-compare"
    work.mkdir(parents=True, exist_ok=True)
    clean: dict[str, list[np.ndarray]] = {}
    for voice, lines in VOICES.items():
        clean[voice] = []
        for i, text in enumerate(lines):
            wav = work / f"{zlib.crc32((voice + text).encode())}.wav"
            if not wav.exists():
                tts.speak(text, wav, voice=voice, rate=(i % 3) - 1)
            clean[voice].append(load(str(wav)))

    results: dict = {}
    for model, path in MODELS.items():
        ex = extractor(path)
        res: dict = {}
        # Velocidad: tramos de 3 s del audio real.
        pieces = [audio[i * RATE * 3 : (i + 1) * RATE * 3] for i in range(10, 40)]
        t0 = time.perf_counter()
        for p in pieces:
            embed(ex, [p])
        res["ms_por_tramo_3s"] = round((time.perf_counter() - t0) / len(pieces) * 1000, 1)

        for label, snr in (("sinteticas_limpias", None), ("sinteticas_ruido_10dB", 10), ("sinteticas_ruido_5dB", 5)):

            def cond(x, k, snr=snr):
                return x if snr is None else mix(x, audio, snr, (k * 7919 * RATE // 10) % max(1, len(audio) - len(x)))

            enrolled = {v: embed(ex, [cond(x, k) for k, x in enumerate(c[:ENROLL])]) for v, c in clean.items()}
            tests = [(v, embed(ex, [cond(x, k + 10)])) for v, c in clean.items() for k, x in enumerate(c[ENROLL:])]
            res[label] = evaluate(enrolled, tests)

        # Video real: turnos de >= 2 s; huella con los de la 1.ª mitad, se reconocen los de la 2.ª.
        dur = len(audio) / RATE
        turns = [t for t in diar["turns"] if t["end"] - t["start"] >= 2.0]
        names = {s["id"]: s["label"] for s in diar["speakers"]}
        enrolled, tests = {}, []
        for sid, name in names.items():
            first = sorted(
                [t for t in turns if t["speaker"] == sid and t["start"] < dur / 2], key=lambda t: t["start"] - t["end"]
            )[:8]
            second = [t for t in turns if t["speaker"] == sid and t["start"] >= dur / 2]
            if not first or not second:
                continue
            enrolled[name] = embed(ex, [audio[int(t["start"] * RATE) : int(t["end"] * RATE)] for t in first])
            tests += [
                (name, embed(ex, [audio[int(t["start"] * RATE) : int(min(t["end"], t["start"] + 3) * RATE)]]))
                for t in second
            ]
        res["video_real"] = (
            evaluate(enrolled, tests)
            if len(enrolled) >= 2
            else {"nota": "menos de 2 hablantes con turnos en ambas mitades"}
        )
        res["video_real_hablantes"] = list(enrolled)
        results[model] = res
        print(model, json.dumps(res, ensure_ascii=False))
    (ROOT / "temp" / "voice-compare.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
