"""Fase 12: efectos de voz (FFmpeg, sin modelos). Se miden sobre una «voz» sintética de tono conocido: el tono que sale,
las bandas que deja pasar el teléfono, el retardo del eco, la sincronía y que el eco no invada el clip siguiente."""

import subprocess

import numpy as np
import pytest
from audio_helpers import SR, stereo, write_wav
from fastapi.testclient import TestClient
from timeline_helpers import SEC, edit, make_doc

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.audio import analysis
from vedit_engine.audio.filters import VOICE_FX, clip_chain, has_processing
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import TimelineError

F0 = 150.0


def voice(seconds=2.0, f0=F0, starts=(0.5,), length=0.6) -> np.ndarray:
    """Ráfagas con 7 armónicos de `f0` (timbre de voz) que empiezan en `starts`."""
    t = np.arange(int(seconds * SR)) / SR
    sig = np.zeros_like(t)
    for s0 in starts:
        m = (t >= s0) & (t < s0 + length)
        sig[m] = sum(np.sin(2 * np.pi * f0 * k * t[m]) / k for k in range(1, 8)) * 0.15
    return sig


def fx(samples: np.ndarray, name: str) -> np.ndarray:
    """Pasa `samples` (mono) por la cadena del efecto, sin pérdidas; devuelve el canal izquierdo."""
    raw = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
         "-af", ",".join(clip_chain({"voice_fx": name})), "-f", "f32le", "-ar", str(SR), "-ac", "2", "-"],
        input=stereo(samples).astype("<f4").tobytes(), capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, "<f4").reshape(-1, 2)[:, 0]


def fundamental(x: np.ndarray) -> float:
    """Frecuencia del primer armónico fuerte (el más grave por encima del 30 % del máximo, entre 50 y 400 Hz)."""
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    freqs = np.fft.rfftfreq(len(x), 1 / SR)
    band = (freqs > 50) & (freqs < 400)
    s, f = spec[band], freqs[band]
    if s.max() <= 0:
        return 0.0
    first = np.argmax(s > 0.3 * s.max())  # borde del primer pico: su máximo está en los 20 Hz siguientes
    near = (f >= f[first]) & (f < f[first] + 20)
    return float(f[near][np.argmax(s[near])])


def onset_ms(x: np.ndarray, s0: float) -> float:
    env = np.convolve(np.abs(x), np.ones(96) / 96, "same")
    w = env[int((s0 - 0.25) * SR) : int((s0 + 0.25) * SR)]
    return (np.argmax(w > 0.3 * w.max()) / SR - 0.25) * 1000


def test_voice_fx_is_validated_and_listed(tmp_path):
    doc, ids = make_doc({"a": write_wav(tmp_path / "a.wav", stereo(voice(1.0)))}, ["a"])
    doc, info = edit(doc, op="clip.add", media_id=ids["a"], start=0)
    with pytest.raises(TimelineError):
        edit(doc, op="clip.update", clip_id=info["clip_id"], params={"voice_fx": "pato"})
    edit(doc, op="clip.update", clip_id=info["clip_id"], params={"voice_fx": "robot"})
    assert has_processing({"voice_fx": "eco"}) and clip_chain({"voice_fx": None}) == []
    app = create_app(Settings(token="t", data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        listed = c.get("/api/audio/voice-fx", headers={TOKEN_HEADER: "t"}).json()["effects"]
    assert [e["id"] for e in listed] == list(VOICE_FX) and listed[0]["label"] == "Voz grave"


@pytest.mark.integration
@pytest.mark.parametrize(("name", "semitones"), [("grave", -4), ("aguda", 4), ("ardilla", 7), ("monstruo", -7)])
def test_pitch_effects_move_the_voice_and_keep_it_in_sync(name, semitones):
    src = voice(3.0, starts=(0.5, 1.5), length=0.8)
    out = fx(src, name)
    assert len(out) == len(src)  # misma duración: solo cambia el tono
    got = fundamental(out[int(0.6 * SR) : int(1.2 * SR)])
    want = F0 * 2 ** (semitones / 12)
    assert abs(got / want - 1) < 0.03, (name, got, want)
    for s0 in (0.5, 1.5):  # el comienzo de cada sílaba no se mueve más de 20 ms (medido: −16…+7)
        assert abs(onset_ms(out, s0) - onset_ms(src, s0)) < 20, (name, s0, onset_ms(out, s0))


@pytest.mark.integration
def test_telephone_keeps_the_middle_band_only():
    t = np.arange(2 * SR) / SR
    tones = {f: np.sin(2 * np.pi * f * t) * 0.1 for f in (100, 1000, 8000)}
    for f, sig in tones.items():
        out = fx(sig, "telefono")[SR // 2 :]
        change = analysis.band_level_db(out[:, None], SR, f) - analysis.band_level_db(sig[SR // 2 :, None], SR, f)
        if f == 1000:
            assert change > -1, change  # la voz pasa (el compresor no la baja a este nivel)
        else:
            assert change < -20, (f, change)  # graves y agudos fuera, como en un teléfono


@pytest.mark.integration
def test_echo_repeats_the_sound_after_250_and_500_ms():
    click = np.zeros(2 * SR)
    click[SR // 2 : SR // 2 + 48] = 0.5
    out = np.abs(fx(click, "eco"))
    peak = lambda a, b: out[int(a * SR) : int(b * SR)].max()  # noqa: E731
    direct = peak(0.49, 0.52)
    assert peak(0.6, 0.74) < 0.01 * direct  # silencio antes de la primera repetición
    assert 0.3 < peak(0.74, 0.77) / direct < 0.6  # repetición a 250 ms con la mitad de nivel (decaimiento 0,4 / 0,8)
    assert 0.1 < peak(0.99, 1.02) / direct < 0.4  # segunda repetición a 500 ms, más baja


@pytest.mark.integration
def test_robot_turns_any_voice_into_a_fixed_metallic_tone():
    """Con la fase fija por ventana, el tono que sale lo marca el salto de la ventana (48000 / 256 = 187,5 Hz), no la voz."""
    for f0 in (110.0, 230.0):
        out = fx(voice(2.0, f0=f0, length=1.2), "robot")[int(0.7 * SR) : int(1.5 * SR)]
        spec = np.abs(np.fft.rfft(out * np.hanning(len(out)))) ** 2
        freqs = np.fft.rfftfreq(len(out), 1 / SR)
        near = np.abs(freqs / 187.5 - np.round(freqs / 187.5)) * 187.5 < 6
        assert spec[near & (freqs > 100)].sum() / spec[freqs > 100].sum() > 0.6, f0


@pytest.mark.integration
def test_export_trims_the_echo_to_the_clip(tmp_path):
    """El eco del primer clip no suena dentro del segundo (silencio) y la duración del montaje no cambia."""
    loud = write_wav(tmp_path / "voz.wav", stereo(voice(1.0, starts=(0.6,), length=0.4)))
    quiet = write_wav(tmp_path / "silencio.wav", stereo(np.zeros(SR)))
    doc, ids = make_doc({"v": loud, "s": quiet}, ["v", "s"])
    doc, a = edit(doc, op="clip.add", media_id=ids["v"], start=0)
    doc, _ = edit(doc, op="clip.add", media_id=ids["s"], start=SEC)
    doc, _ = edit(doc, op="clip.update", clip_id=a["clip_id"], params={"voice_fx": "eco"})
    st = ExportSettings(width=320, height=240, fps=None, encoder="libx264", quality="low", fit="contain")
    report = run_export(build_plan(doc, st), tmp_path / "out", tmp_path / "tmp", "eco")
    assert report["ok"], report["problems"]
    out = analysis.decode_pcm(report["path"])
    assert abs(len(out) / SR - 2.0) < 0.05
    tail = np.abs(out[int(1.05 * SR) : int(1.9 * SR)]).max()  # sin recortar, el eco (250 y 500 ms) sonaría aquí
    assert tail < 0.003, tail
    assert np.abs(out[int(0.75 * SR) : int(0.95 * SR)]).max() > 0.02  # dentro del clip sí hay eco
