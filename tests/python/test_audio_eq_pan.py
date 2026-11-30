"""Fase 12: ecualizador paramétrico y panorámica del clip.

Se miden con FFmpeg sobre señales conocidas y se comparan con las fórmulas de los filtros (las de Web Audio, que son
las que usa la reproducción del editor y la curva que dibuja la interfaz)."""

import math
import subprocess

import numpy as np
import pytest
from audio_helpers import SR, sine, stereo, write_wav
from test_audio import render_audio
from timeline_helpers import edit, make_doc

from vedit_core.schemas import validate
from vedit_engine.audio import analysis
from vedit_engine.audio.filters import clip_chain, has_processing, pan_filter
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import TimelineError


def biquad_db(band: dict, f: float, sr: float = SR) -> float:
    """Respuesta (dB) de una banda en `f` con las fórmulas de Web Audio (RBJ; estantes con pendiente 1)."""
    a = 10 ** (band["gain"] / 40)
    w0 = 2 * math.pi * band["freq"] / sr
    cos, sin = math.cos(w0), math.sin(w0)
    if band["type"] == "peak":
        alpha = sin / (2 * band["q"])
        b = (1 + alpha * a, -2 * cos, 1 - alpha * a)
        d = (1 + alpha / a, -2 * cos, 1 - alpha / a)
    else:
        alpha = sin / 2 * math.sqrt(2)  # pendiente 1
        k = 2 * math.sqrt(a) * alpha
        if band["type"] == "lowshelf":
            b = (a * ((a + 1) - (a - 1) * cos + k), 2 * a * ((a - 1) - (a + 1) * cos), a * ((a + 1) - (a - 1) * cos - k))
            d = ((a + 1) + (a - 1) * cos + k, -2 * ((a - 1) + (a + 1) * cos), (a + 1) + (a - 1) * cos - k)
        else:
            b = (a * ((a + 1) + (a - 1) * cos + k), -2 * a * ((a - 1) + (a + 1) * cos), a * ((a + 1) + (a - 1) * cos - k))
            d = ((a + 1) - (a - 1) * cos + k, 2 * ((a - 1) - (a + 1) * cos), (a + 1) - (a - 1) * cos - k)
    z = np.exp(-1j * 2 * math.pi * f / sr)
    h = (b[0] + b[1] * z + b[2] * z * z) / (d[0] + d[1] * z + d[2] * z * z)
    return 20 * math.log10(abs(h))


BANDS = [
    {"type": "lowshelf", "freq": 150, "gain": -6, "q": 1},
    {"type": "peak", "freq": 1000, "gain": 8, "q": 2},
    {"type": "peak", "freq": 3500, "gain": -10, "q": 4},
    {"type": "highshelf", "freq": 8000, "gain": 5, "q": 1},
]


def _filtered(samples: np.ndarray, af: str) -> np.ndarray:
    """`samples` (estéreo) por el filtro `af` de FFmpeg, en WAV de coma flotante (sin pérdidas)."""
    raw = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
         "-af", af, "-f", "f32le", "-ar", str(SR), "-ac", "2", "-"],
        input=samples.astype("<f4").tobytes(), capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, "<f4").reshape(-1, 2)


def test_bands_are_validated_and_flat_bands_add_nothing(tmp_path):
    doc, ids = make_doc({"a": write_wav(tmp_path / "a.wav", stereo(sine(440, 1.0)))}, ["a"])
    doc, info = edit(doc, op="clip.add", media_id=ids["a"], start=0)
    cid = info["clip_id"]
    for bad in (
        {"eq_bands": [{"type": "peak", "freq": 10, "gain": 3, "q": 1}]},  # frecuencia demasiado baja
        {"eq_bands": [{"type": "notch", "freq": 1000, "gain": 3, "q": 1}]},
        {"eq_bands": [{"type": "peak", "freq": 1000, "gain": 3}]},  # falta q
        {"eq_bands": [{"type": "peak", "freq": 1000, "gain": 0, "q": 1}] * 7},  # más de 6 bandas
        {"pan": 1.5},
    ):
        with pytest.raises(TimelineError):
            edit(doc, op="clip.update", clip_id=cid, params=bad)
    edit(doc, op="clip.update", clip_id=cid, params={"eq_bands": BANDS, "pan": -0.4})
    assert not has_processing({"eq_bands": [{"type": "peak", "freq": 1000, "gain": 0, "q": 1}]})
    assert len(clip_chain({"eq_bands": BANDS})) == 4
    assert pan_filter(0) is None


@pytest.mark.integration
@pytest.mark.parametrize("freq", [60, 150, 400, 1000, 2000, 3500, 6000, 12000])
def test_ffmpeg_response_matches_the_filter_formula(freq):
    """Lo que se exporta es lo que dibuja la curva y lo que suena en el editor: ±0,3 dB a cada frecuencia."""
    sig = stereo(sine(freq, 1.0, 0.2))
    out = _filtered(sig, ",".join(clip_chain({"eq_bands": BANDS})))
    measured = analysis.band_level_db(out[SR // 4 :], SR, freq) - analysis.band_level_db(sig[SR // 4 :], SR, freq)
    expected = sum(biquad_db(b, freq) for b in BANDS)
    assert abs(measured - expected) < 0.3, (freq, measured, expected)


def _two_tones(amp: float = 0.3) -> np.ndarray:
    """440 Hz solo por la izquierda y 1000 Hz solo por la derecha."""
    return np.stack([sine(440, 1.0, amp), sine(1000, 1.0, amp)], axis=1)


def _levels(out: np.ndarray) -> dict[str, float]:
    return {f"{side}{f}": analysis.band_level_db(out[:, i : i + 1], SR, f) for i, side in enumerate("LR") for f in (440, 1000)}


@pytest.mark.integration
def test_pan_follows_the_web_audio_law():
    sig = _two_tones()
    ref = _levels(sig)["L440"]  # nivel de un tono a ganancia 1
    left = _levels(_filtered(sig, pan_filter(-1)))
    assert abs(left["L440"] - ref) < 0.1 and abs(left["L1000"] - ref) < 0.1  # todo por la izquierda
    assert left["R440"] < ref - 60 and left["R1000"] < ref - 60
    half = _levels(_filtered(sig, pan_filter(0.5)))  # a medio camino a la derecha: cos(π/4) y sin(π/4)
    assert abs(half["L440"] - (ref - 3.01)) < 0.1 and abs(half["R440"] - (ref - 3.01)) < 0.1
    assert abs(half["R1000"] - ref) < 0.1 and half["L1000"] < ref - 60


@pytest.mark.integration
def test_export_applies_pan_and_the_parametric_eq(tmp_path):
    dirs = tmp_path / "exports", tmp_path / "temp"
    # Señal baja: con +9 dB y los dos tonos en un canal no debe llegar al limitador de la exportación.
    plain, _ = render_audio(tmp_path, dirs, _two_tones(0.08), name="p0")
    done, _ = render_audio(tmp_path, dirs, _two_tones(0.08), name="p1", params={
        "pan": 1, "eq_bands": [{"type": "peak", "freq": 1000, "gain": 9, "q": 2}]})  # fmt: skip
    a, b = _levels(analysis.decode_pcm(plain)), _levels(analysis.decode_pcm(done))
    assert b["L440"] < a["L440"] - 40 and b["L1000"] < a["L1000"] - 40  # a la derecha del todo
    eq440 = biquad_db({"type": "peak", "freq": 1000, "gain": 9, "q": 2}, 440)
    assert abs(b["R440"] - a["L440"] - eq440) < 1.0  # el tono de la izquierda pasa entero a la derecha
    assert abs(b["R1000"] - a["R1000"] - biquad_db({"type": "peak", "freq": 1000, "gain": 9, "q": 2}, 1000)) < 1.0


# ---- Panorámica de pista (mezclador) ---------------------------------------------------------------------------------


def test_track_pan_is_validated_and_undoable(tmp_path):
    doc, ids = make_doc({"a": write_wav(tmp_path / "a.wav", stereo(sine(440, 1.0)))}, ["a"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["a"], start=0)
    track = doc["timeline"]["tracks"][0]["id"]
    for bad in (1.5, "izquierda", True):
        with pytest.raises(TimelineError):
            edit(doc, op="track.update", track_id=track, pan=bad)
    after, _ = edit(doc, op="track.update", track_id=track, pan=-0.5)
    assert after["timeline"]["tracks"][0]["pan"] == -0.5
    validate("project", after)  # el esquema del proyecto admite el campo nuevo


@pytest.mark.integration
def test_track_pan_is_applied_after_the_clip_pan(tmp_path):
    """Clip a la derecha del todo y pista a la izquierda del todo: el sonido acaba entero a la izquierda (dos panorámicas
    seguidas, igual que los dos StereoPannerNode del editor)."""
    wav = write_wav(tmp_path / "t.wav", _two_tones(0.08))
    doc, ids = make_doc({"a": wav}, ["a"])
    doc, info = edit(doc, op="clip.add", media_id=ids["a"], start=0)
    doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params={"pan": 1})
    doc, _ = edit(doc, op="track.update", track_id=doc["timeline"]["tracks"][0]["id"], pan=-1)
    st = ExportSettings(width=320, height=240, fps=None, encoder="libx264", quality="low", fit="contain")
    report = run_export(build_plan(doc, st), tmp_path / "out", tmp_path / "tmp", "pistas")
    assert report["ok"], report["problems"]
    lv = _levels(analysis.decode_pcm(report["path"]))
    ref = _levels(_two_tones(0.08))["L440"]
    assert lv["R440"] < ref - 40 and lv["R1000"] < ref - 40  # nada a la derecha
    assert abs(lv["L440"] - ref) < 1 and abs(lv["L1000"] - ref) < 1  # los dos tonos enteros a la izquierda
