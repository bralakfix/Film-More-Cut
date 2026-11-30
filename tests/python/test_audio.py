"""Audio (Fase 5): cadena de filtros por clip, normalización de sonoridad EBU R128, recortes, zumbido y ruido.

Todo se mide sobre el archivo realmente exportado con FFmpeg (ebur128 y análisis espectral), con señales de
propiedades conocidas."""

import subprocess

import numpy as np
import pytest
from audio_helpers import SR, sine, stereo, voice_like, white_noise, write_wav
from timeline_helpers import SEC, edit, make_doc

from vedit_core.errors import VeditError
from vedit_engine.audio import analysis
from vedit_engine.audio.filters import clip_chain, has_processing
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import TimelineError, apply_edit

pytestmark = pytest.mark.integration


def settings(**kw) -> ExportSettings:
    base = {"width": 320, "height": 240, "fps": None, "encoder": "libx264", "quality": "low", "fit": "contain"}
    return ExportSettings(**{**base, **kw})


@pytest.fixture
def dirs(tmp_path):
    return tmp_path / "exports", tmp_path / "temp"


def render_audio(tmp_path, dirs, samples, params=None, st=None, name="a"):
    """Exporta `samples` como un clip de audio con `params` y devuelve (ruta del MP4, informe)."""
    wav = write_wav(tmp_path / f"{name}.wav", stereo(samples) if samples.ndim == 1 else samples)
    doc, ids = make_doc({"a": wav}, ["a"])
    doc, info = edit(doc, op="clip.add", media_id=ids["a"], start=0)
    if params:
        doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params=params)
    plan = build_plan(doc, st or settings())
    report = run_export(plan, dirs[0], dirs[1], name)
    assert report["ok"], report["problems"]
    return report["path"], report


# ---- Cadena de filtros ------------------------------------------------------------------------------


def test_chain_is_empty_without_processing_and_follows_a_fixed_order():
    assert clip_chain({}) == [] and not has_processing({"volume_db": -6, "fade_in": 10})
    chain = clip_chain(
        {
            "comp_ratio": 3,
            "eq_high_db": 2,
            "denoise_db": 12,
            "hum_hz": 60,
            "hum_harmonics": 2,
            "highpass_hz": 80,
            "lowpass_hz": 12000,
            "eq_low_db": -3,
            "eq_mid_db": 1,
        }
    )
    names = [f.split("=")[0] for f in chain]
    assert names == [
        "highpass",
        "lowpass",
        "bandreject",
        "bandreject",
        "afftdn",
        "atrim",  # compensa el retardo de afftdn
        "asetpts",
        "apad",
        "bass",
        "equalizer",
        "treble",
        "acompressor",
    ]
    assert chain[2].startswith("bandreject=f=60") and chain[3].startswith("bandreject=f=120")


def test_audio_params_are_validated():
    from vedit_engine.timeline.validate import validate_params

    for bad in (
        {"hum_hz": 55},
        {"highpass_hz": 5},
        {"lowpass_hz": 500},
        {"eq_low_db": 20},
        {"comp_ratio": 0.5},
        {"denoise_db": 99},
        {"comp_threshold_db": 3},
        {"nope": 1},
        {"eq_mid_db": True},
        {"denoise_floor_db": 0},
    ):
        with pytest.raises(TimelineError):
            validate_params(bad)
    validate_params(
        {
            "hum_hz": 50,
            "highpass_hz": 80,
            "lowpass_hz": 16000,
            "eq_low_db": -12,
            "comp_ratio": 20,
            "denoise_db": 0,
            "denoise_floor_db": -50,
        }
    )


def test_processing_params_go_through_clip_update_and_undo():
    from timeline_helpers import make_doc as _make  # noqa: F401

    from vedit_core.jsonpatch import apply_patch

    doc = {
        "schema_version": 4, "id": "p", "name": "T", "created_at": "2026-10-21T00:00:00+00:00",
        "settings": {"width": 320, "height": 240, "fps": {"num": 30, "den": 1}, "sample_rate": 48000},
        "media": [{"id": "a1", "path": "x.wav", "kind": "audio", "fingerprint": "f", "origin": "user", "duration": 10 * SEC,
                   "probe": {"kind": "audio", "audio": {"codec": "pcm", "channels": 2, "sample_rate": 48000}, "video": None}}],
        "timeline": {"tracks": []}, "captions": [],
    }  # fmt: skip
    r = apply_edit(doc, {"op": "clip.add", "media_id": "a1", "start": 0})
    doc, _ = apply_patch(doc, r.patch)
    clip_id = r.info["clip_id"]
    r = apply_edit(doc, {"op": "clip.update", "clip_id": clip_id, "params": {"hum_hz": 60, "eq_low_db": 3}})
    assert r.label == "Ajustar zumbido, ecualizador"
    after, inverse = apply_patch(doc, r.patch)
    assert after["timeline"]["tracks"][0]["clips"][0]["params"] == {"hum_hz": 60, "eq_low_db": 3}
    back, _ = apply_patch(after, inverse)
    assert back == doc
    with pytest.raises(TimelineError):
        apply_edit(doc, {"op": "clip.update", "clip_id": clip_id, "params": {"hum_hz": 45}})


# ---- Sonoridad EBU R128 ------------------------------------------------------------------------------


@pytest.mark.parametrize(("target", "source_rms"), [(-14, -30), (-16, -18), (-23, -26)])
def test_loudness_normalization_reaches_target_within_one_lu(tmp_path, dirs, target, source_rms):
    sig = voice_like(24, rms_db=source_rms)
    path, report = render_audio(tmp_path, dirs, sig, st=settings(loudness_lufs=target), name=f"n{target}")
    loud = report["loudness"]
    measured = analysis.measure_loudness(path)
    assert abs(measured["integrated_lufs"] - target) <= 1.0, (measured, loud)
    assert loud["normalized"] and loud["within_tolerance"] and abs(loud["achieved_lufs"] - target) <= 1.0
    assert measured["true_peak_dbtp"] <= -1.0 + 0.5, (
        f"pico real {measured['true_peak_dbtp']} dBTP por encima del límite"
    )
    # Sin normalizar, el mismo montaje queda donde estaba: normalizar es lo que cambia la sonoridad
    raw_path, raw_report = render_audio(tmp_path, dirs, sig, name=f"raw{target}")
    assert "loudness" not in raw_report
    raw = analysis.measure_loudness(raw_path)["integrated_lufs"]
    assert abs(raw - loud["input_lufs"]) <= 1.5 and abs(raw - target) > 1.5 or abs(raw - target) <= 1.0


def test_normalization_applies_a_constant_gain_not_compression(tmp_path, dirs):
    """El modo lineal conserva la dinámica: el rango de sonoridad medido apenas cambia."""
    sig = voice_like(24, rms_db=-30)
    path, report = render_audio(tmp_path, dirs, sig, st=settings(loudness_lufs=-14), name="lin")
    before = analysis.measure_loudness(render_audio(tmp_path, dirs, sig, name="lin0")[0])["lra"]
    after = analysis.measure_loudness(path)["lra"]
    assert abs(after - before) <= 1.5, (before, after)


def test_silent_montage_is_not_normalized(tmp_path, dirs):
    path, report = render_audio(tmp_path, dirs, np.zeros(SR * 3), st=settings(loudness_lufs=-14), name="mute")
    assert report["loudness"]["normalized"] is False and report["loudness"]["within_tolerance"]


def test_loudness_target_validation():
    profile = {"width": 640, "height": 480, "encoder": "libx264", "quality": "low", "fit": "contain", "id": "t"}
    with pytest.raises(VeditError):
        ExportSettings.from_profile(profile, loudness_lufs=-3)
    with pytest.raises(VeditError):
        ExportSettings.from_profile(profile, true_peak_db=2)
    assert ExportSettings.from_profile(profile, loudness_lufs=-14).loudness_lufs == -14
    assert (
        ExportSettings.from_dict(ExportSettings.from_profile(profile, loudness_lufs=-16).to_dict()).loudness_lufs == -16
    )


# ---- Recortes (clipping) ---------------------------------------------------------------------------------


def test_clipping_is_detected_in_a_saturated_signal_and_not_in_a_clean_one():
    clean = stereo(sine(440, 2, 0.5))
    saturated = stereo(np.clip(sine(440, 2, 1.8), -1, 1))
    assert analysis.find_clipping(clean)["runs"] == 0
    found = analysis.find_clipping(saturated)
    # Una senoidal de 440 Hz tiene 880 cruces del tope por segundo: 2 s → 1760 recortes
    assert found["runs"] >= 1700 and found["ratio"] > 0.1 and found["spans"][0][0] < 0.01
    isolated = np.zeros((1000, 2))
    isolated[500] = 1.0  # una muestra aislada al tope no es un recorte
    assert analysis.find_clipping(isolated)["runs"] == 0


def test_analyze_reports_loudness_peak_clipping_noise_and_hum(tmp_path):
    sig = np.concatenate([np.zeros(SR), np.clip(sine(300, 3, 1.5), -1, 1), np.zeros(SR)])
    wav = write_wav(tmp_path / "sat.wav", stereo(sig))
    rep = analysis.analyze(wav)
    assert rep["clipping"]["runs"] > 100 and rep["sample_peak_db"] >= -0.1
    assert rep["true_peak_dbtp"] is not None and rep["true_peak_dbtp"] >= -0.5
    assert rep["noise_floor_db"] < -80 and rep["integrated_lufs"] is not None
    assert rep["duration_s"] == pytest.approx(5, abs=0.01)
    clean = analysis.analyze(write_wav(tmp_path / "clean.wav", stereo(voice_like(6, -26))))
    assert clean["clipping"]["runs"] == 0 and clean["sample_peak_db"] < -3


# ---- Zumbido (50/60 Hz) -----------------------------------------------------------------------------------


def hum(freq: float, seconds: float, amp: float = 0.05, harmonics: int = 3) -> np.ndarray:
    return sum(sine(freq * k, seconds, amp / k) for k in range(1, harmonics + 1))


@pytest.mark.parametrize("freq", [50, 60])
def test_hum_filter_attenuates_the_mains_band_without_touching_the_voice(tmp_path, dirs, freq):
    voice = voice_like(10, rms_db=-24)
    sig = voice + hum(freq, 10)
    src = write_wav(tmp_path / "h.wav", stereo(sig))
    before = analysis.band_level_db(analysis.decode_pcm(src), SR, freq)
    path, _ = render_audio(tmp_path, dirs, sig, params={"hum_hz": freq, "hum_harmonics": 3}, name=f"hum{freq}")
    after_samples = analysis.decode_pcm(path)
    after = analysis.band_level_db(after_samples, SR, freq)
    assert before - after >= 30, f"atenuación en {freq} Hz: {before - after:.1f} dB"
    # La voz (banda ancha) casi no cambia: el nivel de una banda sin zumbido varía menos de 1,5 dB
    ref = analysis.band_level_db(analysis.decode_pcm(src), SR, 700, 40)
    assert abs(ref - analysis.band_level_db(after_samples, SR, 700, 40)) <= 1.5


@pytest.mark.parametrize("freq", [50, 60])
def test_hum_filter_removes_the_harmonics_too(tmp_path, dirs, freq):
    sig = hum(freq, 6, amp=0.2, harmonics=4)
    src = analysis.decode_pcm(write_wav(tmp_path / "ph.wav", stereo(sig)))
    path, _ = render_audio(tmp_path, dirs, sig, params={"hum_hz": freq, "hum_harmonics": 3}, name=f"ph{freq}")
    out = analysis.decode_pcm(path)
    for k in (1, 2, 3):
        assert analysis.band_level_db(src, SR, freq * k) - analysis.band_level_db(out, SR, freq * k) >= 25, k
    # El cuarto armónico queda fuera de lo configurado (3): no se toca
    assert abs(analysis.band_level_db(src, SR, freq * 4) - analysis.band_level_db(out, SR, freq * 4)) <= 1.5


def test_hum_filter_off_leaves_the_hum(tmp_path, dirs):
    sig = voice_like(6, -24) + hum(60, 6)
    path, _ = render_audio(tmp_path, dirs, sig, name="nohum")
    assert analysis.band_level_db(analysis.decode_pcm(path), SR, 60) > -50


# ---- Reducción de ruido, ecualizador y compresor -----------------------------------------------------------


def test_denoise_lowers_the_noise_floor_and_keeps_the_voice(tmp_path, dirs):
    voice = voice_like(12, rms_db=-24)
    sig = voice + white_noise(12, rms_db=-46)
    src_floor = analysis.noise_floor_db(stereo(sig))
    path, _ = render_audio(tmp_path, dirs, sig, params={"denoise_db": 24}, name="dn")
    out = analysis.decode_pcm(path)
    assert src_floor - analysis.noise_floor_db(out) >= 8, (src_floor, analysis.noise_floor_db(out))
    # La voz se conserva: el nivel del tramo con habla baja menos de 3 dB
    loud_before = float(np.sqrt(np.mean(stereo(sig)[SR : 4 * SR] ** 2)))
    loud_after = float(np.sqrt(np.mean(out[SR : 4 * SR] ** 2)))
    assert analysis.db(loud_after) - analysis.db(loud_before) > -3


def test_noise_reduction_off_changes_nothing(tmp_path, dirs):
    sig = voice_like(6, -24) + white_noise(6, -46)
    path, _ = render_audio(tmp_path, dirs, sig, params={"denoise_db": 0}, name="dn0")
    assert abs(analysis.noise_floor_db(analysis.decode_pcm(path)) - analysis.noise_floor_db(stereo(sig))) < 1.5


def test_equalizer_boosts_and_cuts_the_requested_bands(tmp_path, dirs):
    for freq, key, gain in ((60, "eq_low_db", 9), (1500, "eq_mid_db", 6), (10000, "eq_high_db", -9)):
        sig = sine(freq, 3, 0.1)
        base, _ = render_audio(tmp_path, dirs, sig, name=f"e0{freq}")
        eq, _ = render_audio(tmp_path, dirs, sig, params={key: gain}, name=f"e1{freq}")
        a = analysis.band_level_db(analysis.decode_pcm(base), SR, freq)
        b = analysis.band_level_db(analysis.decode_pcm(eq), SR, freq)
        assert abs((b - a) - gain) <= 2.0, f"{key}: {b - a:.1f} dB, esperado {gain}"


def test_compressor_reduces_the_level_difference(tmp_path, dirs):
    quiet, loud = sine(440, 3, 0.05), sine(440, 3, 0.8)
    sig = np.concatenate([quiet, loud, quiet, loud])
    base, _ = render_audio(tmp_path, dirs, sig, name="c0")
    comp, _ = render_audio(
        tmp_path,
        dirs,
        sig,
        params={"comp_ratio": 6, "comp_threshold_db": -30, "comp_attack_ms": 5, "comp_release_ms": 80},
        name="c1",
    )

    def spread(path):
        x = analysis.decode_pcm(path)
        win = lambda a, b: analysis.db(float(np.sqrt(np.mean(x[int(a * SR) : int(b * SR)] ** 2))))  # noqa: E731
        return win(4.2, 5.5) - win(1.0, 2.5)  # tramo fuerte (3–6 s) frente a tramo suave (0–3 s)

    assert spread(base) - spread(comp) >= 6, (spread(base), spread(comp))


def test_denoise_keeps_the_audio_in_sync_with_the_picture(tmp_path, dirs):
    """afftdn retrasaba el audio ~25 ms: ahora el inicio de una ráfaga cae en el mismo instante con y sin reducción de ruido."""
    sig = white_noise(4.0, -50, seed=5)
    burst = sine(1000, 0.3, 0.5)
    sig[SR : SR + len(burst)] += burst  # ráfaga a 1,000 s
    sig[3 * SR : 3 * SR + len(burst)] += burst  # y a 3,000 s

    def onsets(path):
        cmd = [
            str(ffmpeg.find_ffmpeg().ffmpeg),
            "-v",
            "error",
            "-i",
            str(path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(SR),
            "-f",
            "s16le",
            "-",
        ]
        raw = subprocess.run(cmd, capture_output=True, check=True).stdout
        x = np.abs(np.frombuffer(raw, dtype="<i2").astype(float) / 32768)
        loud = np.flatnonzero(x > 0.2)
        return [loud[0] / SR, loud[loud > 2 * SR][0] / SR]

    plain, _ = render_audio(tmp_path, dirs, sig, name="p")
    cleaned, _ = render_audio(tmp_path, dirs, sig, {"denoise_db": 12, "denoise_floor_db": -50}, name="c")
    for a, b in zip(onsets(plain), onsets(cleaned), strict=True):
        assert abs(a - b) < 0.004, (a, b)
