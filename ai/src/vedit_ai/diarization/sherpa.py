"""Diarización de hablantes (Fase 9b): quién habla y cuándo, con sherpa-onnx en CPU.

Segmentación pyannote 3.0 (MIT) + voz del hablante CAM++ de 3D-Speaker (Apache-2.0) + agrupación por similitud. Se le puede
decir cuántas personas hay (más fiable) o dejar que lo decida un umbral. El audio se decodifica a 16 kHz mono con FFmpeg.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
RATE = 16000
SEGMENTATION = "sherpa-onnx-pyannote-segmentation-3-0/model.onnx"
EMBEDDING = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
DEFAULT_THRESHOLD = 0.8  # umbral de agrupación si no se indica el número de personas (más alto = menos personas)
MIN_SHARE = (
    0.05  # sin número de personas indicado, quien habla menos de esta fracción del habla total no cuenta como hablante
)
MIN_ON, MIN_OFF = (
    0.3,
    0.5,
)  # s: turnos más cortos se descartan; huecos más cortos entre turnos del mismo hablante se unen
MAX_SPEAKERS = 12


@dataclass
class Turn:
    start: float
    end: float
    speaker: int


def decode(
    media: Path, start_s: float = 0.0, duration_s: float | None = None, on_process=lambda _p: None
) -> np.ndarray:
    cmd = [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-ss", f"{start_s:.6f}", "-i", str(media)]
    if duration_s is not None:
        cmd += ["-t", f"{duration_s:.6f}"]
    cmd += ["-vn", "-sn", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_NO_WINDOW)
    on_process(proc)
    out, err = proc.communicate()
    if proc.returncode != 0:
        raise VeditError(
            "diarization.decode_failed", "No se pudo leer el audio del medio.", err.decode("utf-8", "replace")[-300:]
        )
    return np.frombuffer(out, dtype=np.float32)


def merge(turns: list[Turn], gap: float = MIN_OFF) -> list[Turn]:
    """Une turnos consecutivos del mismo hablante separados por menos de `gap` segundos."""
    out: list[Turn] = []
    for t in sorted(turns, key=lambda t: t.start):
        if out and out[-1].speaker == t.speaker and t.start - out[-1].end < gap:
            out[-1] = Turn(out[-1].start, max(out[-1].end, t.end), t.speaker)
        else:
            out.append(t)
    return out


def relabel_by_talk_time(turns: list[Turn]) -> list[Turn]:
    """Numera los hablantes por tiempo total de habla (el 0 es quien más habla): etiquetas estables y legibles."""
    totals: dict[int, float] = {}
    for t in turns:
        totals[t.speaker] = totals.get(t.speaker, 0.0) + (t.end - t.start)
    order = {s: i for i, s in enumerate(sorted(totals, key=lambda s: -totals[s]))}
    return [Turn(t.start, t.end, order[t.speaker]) for t in turns]


def prune_minor(turns: list[Turn], min_share: float = MIN_SHARE) -> list[Turn]:
    """Quita los hablantes con menos de `min_share` del habla total. Con audio real (música, efectos, voces del juego) el
    agrupamiento por umbral parte la misma voz en decenas de grupos pequeños: esos restos no son personas, y sus turnos se
    quedan sin hablante en vez de inventarle uno. Si ninguno llega al mínimo se conserva el mayor."""
    totals: dict[int, float] = {}
    for t in turns:
        totals[t.speaker] = totals.get(t.speaker, 0.0) + (t.end - t.start)
    whole = sum(totals.values())
    if not totals or whole <= 0:
        return turns
    keep = {s for s, v in totals.items() if v / whole >= min_share} or {max(totals, key=lambda s: totals[s])}
    return relabel_by_talk_time([t for t in turns if t.speaker in keep])


def diarize(
    model_dir: Path,
    samples: np.ndarray,
    num_speakers: int | None = None,
    threshold: float = DEFAULT_THRESHOLD,
    progress: Callable[[float], None] = lambda _f: None,
    check: Callable[[], None] = lambda: None,
    threads: int = 4,
) -> list[Turn]:
    """Turnos de habla (segundos desde el inicio de `samples`) con el hablante de cada uno."""
    try:
        import sherpa_onnx
    except ImportError as exc:  # pragma: no cover - dependencia declarada
        raise VeditError("diarization.no_engine", "Falta el motor de diarización (sherpa-onnx).") from exc
    seg, emb = model_dir / SEGMENTATION, model_dir / EMBEDDING
    if not seg.is_file() or not emb.is_file():
        raise VeditError(
            "models.not_installed", "Falta el modelo de diarización. Descárgalo desde el panel de modelos."
        )
    if num_speakers is not None and not 1 <= num_speakers <= MAX_SPEAKERS:
        raise VeditError("diarization.bad_speakers", f"El número de personas debe estar entre 1 y {MAX_SPEAKERS}.")
    if not 0.1 <= threshold <= 0.95:
        raise VeditError("diarization.bad_threshold", "El umbral debe estar entre 0,1 y 0,95.")
    if len(samples) < RATE:
        raise VeditError("diarization.too_short", "El audio es demasiado corto para separar hablantes.")
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(seg)),
            num_threads=threads,
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(emb), num_threads=threads),
        clustering=sherpa_onnx.FastClusteringConfig(num_clusters=num_speakers or -1, threshold=threshold),
        min_duration_on=MIN_ON,
        min_duration_off=MIN_OFF,
    )
    if not config.validate():
        raise VeditError("diarization.bad_config", "La configuración del modelo de diarización no es válida.")
    sd = sherpa_onnx.OfflineSpeakerDiarization(config)
    assert sd.sample_rate == RATE

    def callback(done: int, total: int) -> int:
        check()  # una cancelación lanza una excepción que atraviesa el motor
        progress(min(0.99, done / max(1, total)))
        return 0

    result = sd.process(samples, callback=callback).sort_by_start_time()
    turns = [Turn(float(r.start), float(r.end), int(r.speaker)) for r in result]
    turns = merge(turns)
    if num_speakers is None:
        turns = prune_minor(turns)
    return relabel_by_talk_time(turns)
