"""Reconocimiento de voces: «huella» de cada hablante y emparejamiento con voces guardadas por el usuario.

Usa el mismo modelo de voces que separa hablantes (CAM++ de 3D-Speaker, dentro del paquete de diarización ya instalado):
no hace falta descargar nada. La huella es un vector de 192 números normalizado; dos huellas de la misma persona se
parecen (producto escalar = coseno) más que las de personas distintas.

Calibrado el 2026-11-05:
- voces sintéticas de Windows (Sabina, David, Zira): misma voz 0,89–0,95; distintas 0,10–0,34;
- video real del usuario (2 h 44 min), huella de la 1.ª mitad frente a la 2.ª: misma persona 0,94 / 0,78 / 0,63;
  personas distintas 0,15–0,58.
Por eso el emparejamiento es prudente: solo pone un nombre si el parecido llega a MATCH_THRESHOLD y supera al siguiente
candidato en MATCH_MARGIN; si no, el hablante queda sin nombre para que lo ponga el usuario.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import numpy as np

from vedit_core.errors import VeditError

from . import sherpa

MATCH_THRESHOLD = 0.60
MATCH_MARGIN = 0.10
MIN_TURN_S = 1.5  # los turnos más cortos dan huellas poco fiables
MAX_TURN_S = 8.0  # de cada turno se usan como mucho estos segundos
MAX_SPEECH_S = 60.0  # y como mucho esto en total por hablante (bastan para una huella estable)


def _extractor(model_dir: Path, threads: int = 4):
    try:
        import sherpa_onnx
    except ImportError as exc:  # pragma: no cover - dependencia declarada
        raise VeditError("diarization.no_engine", "Falta el motor de diarización (sherpa-onnx).") from exc
    model = model_dir / sherpa.EMBEDDING
    if not model.is_file():
        raise VeditError("models.not_installed", "Falta el modelo de voces. Descárgalo desde el panel de modelos.")
    return sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model), num_threads=threads)
    )


def normalize(v: Iterable[float]) -> np.ndarray:
    a = np.asarray(list(v) if not isinstance(v, np.ndarray) else v, dtype=np.float32)
    n = float(np.linalg.norm(a))
    return a / n if n > 0 else a


def speaker_prints(
    model_dir: Path, samples: np.ndarray, turns: list, rate: int = sherpa.RATE
) -> dict[int, list[float]]:
    """Huella de cada hablante con sus turnos más largos (hasta MAX_SPEECH_S). Un hablante sin turnos de al menos
    MIN_TURN_S no tiene huella (no se podrá reconocer ni guardar)."""
    ex = _extractor(model_dir)
    by_speaker: dict[int, list] = {}
    for t in turns:
        if t.end - t.start >= MIN_TURN_S:
            by_speaker.setdefault(t.speaker, []).append(t)
    out: dict[int, list[float]] = {}
    for speaker, ts in by_speaker.items():
        stream = ex.create_stream()
        used = 0.0
        for t in sorted(ts, key=lambda x: x.start - x.end):  # los más largos primero
            if used >= MAX_SPEECH_S:
                break
            length = min(t.end - t.start, MAX_TURN_S, MAX_SPEECH_S - used)
            a = int(t.start * rate)
            chunk = samples[a : a + int(length * rate)]
            if len(chunk):
                stream.accept_waveform(rate, np.ascontiguousarray(chunk, dtype=np.float32))
                used += len(chunk) / rate
        stream.input_finished()
        out[speaker] = [round(float(x), 6) for x in normalize(ex.compute(stream))]
    return out


def match(prints: dict[int, list[float]], voices: list[dict]) -> dict[int, dict]:
    """Empareja hablantes con voces guardadas ({id, name, embedding}). Cada voz se asigna como mucho a un hablante (al
    que más se le parece). Devuelve {hablante: {voice_id, name, score}} solo para los reconocidos con seguridad."""
    if not prints or not voices:
        return {}
    vecs = [(v, normalize(v["embedding"])) for v in voices if v.get("embedding")]
    scores: list[tuple[float, int, dict]] = []
    for speaker, p in prints.items():
        pv = normalize(p)
        ranked = sorted(((float(pv @ e), v) for v, e in vecs), key=lambda x: -x[0])
        top, second = ranked[0][0], (ranked[1][0] if len(ranked) > 1 else -1.0)
        if top >= MATCH_THRESHOLD and top - second >= MATCH_MARGIN:
            scores.append((top, speaker, ranked[0][1]))
    out: dict[int, dict] = {}
    taken: set[str] = set()
    for score, speaker, voice in sorted(scores, key=lambda x: -x[0]):
        if voice["id"] in taken or speaker in out:
            continue
        taken.add(voice["id"])
        out[speaker] = {"voice_id": voice["id"], "name": voice["name"], "score": round(score, 3)}
    return out


def _embed(ex, samples: np.ndarray, start: float, end: float, rate: int) -> np.ndarray:
    stream = ex.create_stream()
    a = int(start * rate)
    stream.accept_waveform(
        rate, np.ascontiguousarray(samples[a : a + int(min(end - start, MAX_TURN_S) * rate)], dtype=np.float32)
    )
    stream.input_finished()
    return normalize(ex.compute(stream))


WINDOW_S = 3.0  # las intervenciones largas se reconocen por tramos de este largo (una puede unir dos voces)


def _pieces(t) -> list[tuple[float, float]]:
    """Tramos de unos WINDOW_S de una intervención (el último absorbe un resto corto)."""
    n = max(1, int((t.end - t.start) // WINDOW_S))
    step = (t.end - t.start) / n
    return [(t.start + i * step, t.start + (i + 1) * step) for i in range(n)]


def recognize_turns(
    model_dir: Path, samples: np.ndarray, turns: list, library: list[dict], recognized: dict[int, dict],
    rate: int = sherpa.RATE,
) -> tuple[list, dict[int, dict]]:  # fmt: skip
    """Reconoce la voz de cada intervención con las voces guardadas, por tramos de unos WINDOW_S. Si un tramo suena
    claramente a otra persona guardada que la de su grupo, pasa a esa persona: corrige que la separación junte dos voces
    (pasaba con audios cortos: dos frases seguidas de dos personas quedaban en una sola intervención). Devuelve
    (turnos, reconocidos) actualizados; los hablantes nuevos llevan ids a continuación de los existentes."""
    if not library:
        return turns, recognized
    ex = _extractor(model_dir)
    recognized = dict(recognized)
    by_voice = {r["voice_id"]: s for s, r in recognized.items()}
    next_id = max([t.speaker for t in turns] + list(recognized) + [-1]) + 1
    out: list = []
    for t in turns:
        if t.end - t.start < MIN_TURN_S:
            out.append(t)
            continue
        for a, b in _pieces(t):
            found = match({0: list(_embed(ex, samples, a, b, rate))}, library).get(0)
            current = recognized.get(t.speaker)
            speaker = t.speaker
            if found is not None and not (current and current["voice_id"] == found["voice_id"]):
                speaker = by_voice.get(found["voice_id"])
                if speaker is None:  # una persona guardada que no era la de ningún grupo
                    speaker, next_id = next_id, next_id + 1
                    by_voice[found["voice_id"]] = speaker
                    recognized[speaker] = found
            if out and out[-1].speaker == speaker and abs(out[-1].end - a) < 1e-6:
                out[-1] = type(t)(out[-1].start, b, speaker)  # tramos seguidos de la misma persona: uno
            else:
                out.append(type(t)(a, b, speaker))
    return out, recognized


MIN_SAMPLE_S = 2.0  # con menos voz en total, la huella no es fiable (una frase de ~3 s ya da 0,89–0,95)


def print_from_chunks(model_dir: Path, chunks: list[np.ndarray], rate: int = sherpa.RATE) -> tuple[list[float], float]:
    """Huella de una persona con tramos de audio que el usuario sabe que son suyos (p. ej. subtítulos elegidos). Usa
    como mucho MAX_TURN_S de cada tramo y MAX_SPEECH_S en total. Devuelve (huella, segundos usados)."""
    ex = _extractor(model_dir)
    stream = ex.create_stream()
    used = 0.0
    for chunk in sorted(chunks, key=len, reverse=True):  # los más largos primero
        if used >= MAX_SPEECH_S:
            break
        piece = chunk[: int(min(MAX_TURN_S, MAX_SPEECH_S - used) * rate)]
        if len(piece):
            stream.accept_waveform(rate, np.ascontiguousarray(piece, dtype=np.float32))
            used += len(piece) / rate
    if used < MIN_SAMPLE_S:
        raise VeditError(
            "voices.too_short",
            f"Hay {f'{used:.1f}'.replace('.', ',')} s de voz en los subtítulos elegidos y hacen falta al menos "
            f"{MIN_SAMPLE_S:.0f} s: elige más.",
        )
    stream.input_finished()
    return [round(float(x), 6) for x in normalize(ex.compute(stream))], round(used, 2)
