"""Exportación E4: audio (frecuencia, canales, tasa), intermedios para seguir editando (ProRes, DNxHR, CineForm en MOV) y
transparencia (ProRes 4444 y VP9). Archivos reales comprobados con ffprobe y decodificando el canal alfa."""

import subprocess

import numpy as np
import pytest
from timeline_helpers import SEC, edit, make_doc, stream_info

from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export

BASE = {"id": "t", "width": 320, "height": 240, "encoder": "libx264", "quality": "high", "fit": "contain"}

pytestmark = pytest.mark.integration


def _settings(**kw) -> ExportSettings:
    return ExportSettings.from_profile(BASE, **kw)


@pytest.fixture
def clip_doc(media_files):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    return doc


@pytest.fixture(scope="module")
def noise_doc(tmp_path_factory):
    """3 s de ruido rosa estéreo: llena la tasa pedida (con casi todo silencio, AAC se queda muy por debajo)."""
    wav = tmp_path_factory.mktemp("ruido") / "ruido.wav"
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i",
                    "anoisesrc=color=pink:amplitude=0.3:sample_rate=48000", "-t", "3", "-ac", "2", str(wav)],
                   check=True, capture_output=True, timeout=60)  # fmt: skip
    doc, ids = make_doc({"ruido.wav": wav}, ["ruido.wav"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["ruido.wav"], start=0, duration=3 * SEC)
    return doc


def _streams(path):
    data = stream_info(path)
    return {s["codec_type"]: s for s in data["streams"]}, data["format"]


# ---- Audio ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "container,rate,channels,kbps",
    [("mp3", 44100, 1, 128), ("m4a", 48000, 1, 96), ("wav", 44100, 1, None), ("mp4", 44100, 2, 256)],
)
def test_audio_rate_channels_and_bitrate_reach_the_file(noise_doc, tmp_path, container, rate, channels, kbps):
    st = _settings(container=container, audio_rate=rate, audio_channels=channels, audio_bitrate_kbps=kbps)
    report = run_export(build_plan(noise_doc, st), tmp_path, tmp_path / "t", container)
    assert report["ok"], report["problems"]
    audio = _streams(report["path"])[0]["audio"]
    assert (audio["channels"], int(audio["sample_rate"])) == (channels, rate)
    if kbps:  # tasa media dentro de un 15 % (AAC y MP3 a tasa fija aproximada)
        assert abs(int(audio["bit_rate"]) / 1000 - kbps) / kbps < 0.15, audio["bit_rate"]


@pytest.mark.parametrize(
    "overrides,code",
    [
        ({"audio_rate": 22050}, "export.bad_audio"),
        ({"audio_channels": 6}, "export.bad_audio"),
        ({"audio_bitrate_kbps": 500}, "export.bad_audio"),
        ({"container": "webm", "audio_rate": 44100}, "export.bad_combination"),  # Opus solo admite 48 kHz
        ({"container": "mov", "encoder": "prores_ks", "bitrate_kbps": 50000}, "export.bad_combination"),
        ({"alpha": True}, "export.bad_combination"),  # H.264 no guarda transparencia
        ({"container": "mov", "encoder": "dnxhd", "alpha": True}, "export.bad_combination"),
    ],
)
def test_impossible_audio_intermediate_and_alpha_settings_are_refused(overrides, code):
    with pytest.raises(VeditError) as exc:
        _settings(**overrides)
    assert exc.value.code == code


# ---- Intermedios para seguir editando ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "encoder,quality,codec,profile",
    [("prores_ks", "high", "prores", "HQ"), ("prores_ks", "low", "prores", "LT"), ("dnxhd", "high", "dnxhd", "DNXHR HQ"),
     ("dnxhd", "medium", "dnxhd", "DNXHR SQ"), ("cfhd", "high", "cfhd", None)],  # fmt: skip
)
def test_intermediates_are_written_in_mov_with_their_profile(clip_doc, tmp_path, encoder, quality, codec, profile):
    st = _settings(container="mov", encoder=encoder, quality=quality)
    report = run_export(build_plan(clip_doc, st), tmp_path, tmp_path / "t", encoder)
    assert report["ok"], report["problems"]
    video = _streams(report["path"])[0]["video"]
    assert video["codec_name"] == codec and (video["width"], video["height"]) == (320, 240)
    if profile:
        assert video["profile"] == profile
    assert video["pix_fmt"].startswith("yuv422p")  # 4:2:2, como se espera de un intermedio


def test_an_intermediate_is_much_heavier_than_h264(clip_doc, tmp_path):
    h264 = run_export(build_plan(clip_doc, _settings(container="mov")), tmp_path, tmp_path / "t", "h264")
    prores = run_export(build_plan(clip_doc, _settings(container="mov", encoder="prores_ks")), tmp_path, tmp_path / "t", "p")
    assert prores["size_bytes"] > 5 * h264["size_bytes"]  # por eso la ventana avisa de que pesa mucho


# ---- Transparencia ------------------------------------------------------------------------------------------------------


def _alpha_at(path, x, y, vp9=False) -> int:
    dec = ["-c:v", "libvpx-vp9"] if vp9 else []  # el decodificador nativo de VP9 ignora el alfa
    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", *dec, "-i", str(path), "-frames:v", "1", "-vf",
         f"format=rgba,crop=1:1:{x}:{y}", "-f", "rawvideo", "-"],
        capture_output=True, check=True, timeout=60,
    ).stdout  # fmt: skip
    return int(np.frombuffer(out, dtype=np.uint8)[3])


@pytest.mark.parametrize("container,encoder", [("mov", "prores_ks"), ("webm", "libvpx-vp9")])
def test_what_no_clip_covers_is_transparent(media_files, tmp_path, container, encoder):
    """Una imagen reducida al 40 % en el centro: el centro es opaco y las esquinas, transparentes."""
    doc, ids = make_doc(media_files, ["frame.png"])
    doc, info = edit(doc, op="clip.add", media_id=ids["frame.png"], start=0, duration=SEC)
    doc, _ = edit(doc, op="clip.update", clip_ids=[info["clip_id"]], params={"scale": 0.4})
    st = _settings(container=container, encoder=encoder, alpha=True)
    report = run_export(build_plan(doc, st), tmp_path, tmp_path / "t", container)
    assert report["ok"], report["problems"]
    assert report["video"]["alpha"]
    vp9 = container == "webm"
    assert _alpha_at(report["path"], 5, 5, vp9) == 0 and _alpha_at(report["path"], 315, 235, vp9) == 0
    assert _alpha_at(report["path"], 160, 120, vp9) == 255


def test_without_alpha_the_background_stays_opaque_black(media_files, tmp_path):
    doc, ids = make_doc(media_files, ["frame.png"])
    doc, info = edit(doc, op="clip.add", media_id=ids["frame.png"], start=0, duration=SEC)
    doc, _ = edit(doc, op="clip.update", clip_ids=[info["clip_id"]], params={"scale": 0.4})
    report = run_export(build_plan(doc, _settings(container="mov", encoder="prores_ks")), tmp_path, tmp_path / "t", "x")
    assert report["ok"] and not report["video"]["alpha"]
    assert _alpha_at(report["path"], 5, 5) == 255
