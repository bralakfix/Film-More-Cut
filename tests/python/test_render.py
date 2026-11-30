"""Exportación real con FFmpeg: formatos, sincronía A/V tras cortes, composición, errores y cancelación."""

import subprocess
import threading
from fractions import Fraction

import pytest
from timeline_helpers import (
    SEC,
    beep_times,
    edit,
    flash_times,
    make_doc,
    pixel,
    region_mean,
    rms_db,
    stream_info,
    stream_start,
)

from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, get_profile, load_profiles, run_export, verify_output
from vedit_engine.render.runner import check_space, estimate_bytes, unique_path

pytestmark = pytest.mark.integration
PROFILES = None


def settings(**kw) -> ExportSettings:
    base = {"width": 640, "height": 480, "fps": None, "encoder": "libx264", "quality": "low", "fit": "contain"}
    return ExportSettings(**{**base, **kw})


@pytest.fixture
def dirs(tmp_path):
    return tmp_path / "exports", tmp_path / "temp"


def render(doc, st, dirs, name="out", **kw):
    plan = build_plan(doc, st)
    report = run_export(plan, dirs[0], dirs[1], name, **kw)
    return plan, report


def sync_cut_doc(media_files):
    """sync.mp4 (flash+pitido cada segundo, 8 s) → conserva 0–1,5 s y 3,5–6 s del origen (corte de 2 s).
    En el montaje, los destellos deben caer en 0, 1, 2 y 3 s."""
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, info = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=8 * SEC)
    doc, _ = edit(doc, op="clip.split", clip_id=info["clip_id"], time=int(1.5 * SEC))
    track = doc["timeline"]["tracks"][0]
    right = track["clips"][1]["id"]
    doc, _ = edit(doc, op="clip.split", clip_id=right, time=int(3.5 * SEC))
    middle = doc["timeline"]["tracks"][0]["clips"][1]["id"]
    doc, _ = edit(doc, op="clip.delete", clip_ids=[middle], ripple=True)
    # Se conserva hasta 6 s de origen: recorta el final del último clip.
    last = doc["timeline"]["tracks"][0]["clips"][1]
    doc, _ = edit(doc, op="clip.trim", clip_id=last["id"], edge="end", time=int(4.0 * SEC))
    return doc


# ---- Sincronía ---------------------------------------------------------------------------------------


def test_cut_montage_keeps_av_sync_within_one_frame(media_files, dirs):
    doc = sync_cut_doc(media_files)
    tracks = doc["timeline"]["tracks"][0]["clips"]
    assert [(c["timeline_start"] / SEC, c["source_in"] / SEC, c["duration"] / SEC) for c in tracks] == [
        (0, 0, 1.5),
        (1.5, 3.5, 2.5),
    ]
    plan, report = render(doc, settings(), dirs)
    assert report["ok"], report["problems"]

    out = report["path"]
    fps = 30
    flashes = flash_times(out, fps, stream_start(out, "video"))
    beeps = beep_times(out, stream_start(out, "audio"))
    expected = [0.0, 1.0, 2.0, 3.0]
    frame = 1 / fps
    assert len(flashes) == 4 and len(beeps) == 4, (flashes, beeps)
    for i, want in enumerate(expected):
        assert abs(flashes[i] - want) <= frame, f"destello {i}: {flashes[i]:.4f} s, esperado {want}"
        assert abs(beeps[i] - want) <= frame, f"pitido {i}: {beeps[i]:.4f} s, esperado {want}"
        assert abs(flashes[i] - beeps[i]) <= frame, f"desfase A/V {i}: {(beeps[i] - flashes[i]) * 1000:.1f} ms"
    # Medida real (se muestra con -s): desfase máximo audio-video.
    print("desfase A/V (ms):", [round((b - f) * 1000, 1) for b, f in zip(beeps, flashes, strict=True)])


def test_export_matches_timeline_duration(media_files, dirs):
    doc = sync_cut_doc(media_files)
    plan, report = render(doc, settings(), dirs)
    assert abs(report["duration_s"] - 4.0) <= 1 / 30 + 0.025
    info = stream_info(report["path"])
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}


# ---- Formatos ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "profile_id,size",
    [
        ("youtube-1080p", (1920, 1080)),
        ("vertical-1080x1920", (1080, 1920)),
        ("square-1080", (1080, 1080)),
    ],
)
def test_profiles_export_valid_files(profile_id, size, media_files, dirs):
    from vedit_core.paths import get_paths

    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=3 * SEC)
    profile = get_profile(get_paths().config / "export-profiles", profile_id)
    plan, report = render(doc, ExportSettings.from_profile(profile, quality="low"), dirs, name=profile_id)
    assert report["ok"], report["problems"]
    assert (report["video"]["width"], report["video"]["height"]) == size
    assert report["video"]["fps"] == "30/1" and report["audio"]["channels"] == 2


def test_fit_modes_contain_adds_bars_cover_fills(media_files, dirs):
    """4:3 en un lienzo vertical: «contain» deja barras negras arriba; «cover» llena el cuadro."""
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    _, contain = render(doc, settings(width=360, height=640, fit="contain"), dirs, "contain")
    _, cover = render(doc, settings(width=360, height=640, fit="cover"), dirs, "cover")
    # En t=0.05 s hay destello blanco.
    assert pixel(contain["path"], 0.05, 0.5, 0.5) > 200 and pixel(contain["path"], 0.05, 0.5, 0.02) < 40
    assert pixel(cover["path"], 0.05, 0.5, 0.5) > 200 and pixel(cover["path"], 0.05, 0.5, 0.02) > 200


def test_nvenc_when_available(media_files, dirs):
    for enc in ("h264_nvenc", "hevc_nvenc"):
        ok, why = ffmpeg.probe_encoder(enc)
        if not ok:
            pytest.skip(f"{enc} no disponible: {why}")
        doc, ids = make_doc(media_files, ["sync.mp4"])
        doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
        _, report = render(doc, settings(width=1280, height=720, encoder=enc), dirs, enc)
        assert report["ok"], report["problems"]
        assert report["video"]["codec"] == ("hevc" if enc == "hevc_nvenc" else "h264")


def test_x265_export(media_files, dirs):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    _, report = render(doc, settings(encoder="libx265"), dirs)
    assert report["ok"] and report["video"]["codec"] == "hevc"


def test_bitrate_mode(media_files, dirs):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=3 * SEC)
    _, report = render(doc, settings(width=1280, height=720, bitrate_kbps=800), dirs)
    assert report["ok"]
    assert report["size_bytes"] * 8 / 3 / 1000 < 1500  # kb/s aproximados, con el tope de maxrate


# ---- Composición -------------------------------------------------------------------------------------


def test_two_video_tracks_overlay_scale_position_opacity(media_files, dirs):
    doc, ids = make_doc(media_files, ["sync.mp4", "frame.png"])
    doc, a = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    doc, b = edit(doc, op="track.add", kind="video")  # nueva pista arriba
    doc, c = edit(doc, op="clip.add", media_id=ids["frame.png"], start=0, duration=2 * SEC, track_id=b["track_id"])
    doc, _ = edit(doc, op="clip.update", clip_id=c["clip_id"], params={"scale": 0.5, "x": 0.25})
    _, solid = render(doc, settings(), dirs, "solid")
    # Lienzo 640x480; imagen 640x360 al 50 % (320x180), desplazada 0,25 del ancho a la derecha:
    # ocupa x∈[0.5, 1.0], y∈[0.3125, 0.6875]. En t=0.5 el fondo (sync.mp4) es negro (Y=16).
    inside = region_mean(solid["path"], 0.5, 0.55, 0.35, 0.95, 0.65)
    left_of_clip = region_mean(solid["path"], 0.5, 0.05, 0.35, 0.45, 0.65)
    above_clip = region_mean(solid["path"], 0.5, 0.55, 0.02, 0.95, 0.28)
    assert inside > 50, inside
    assert left_of_clip < 20 and above_clip < 20, (left_of_clip, above_clip)

    doc, _ = edit(doc, op="clip.update", clip_id=c["clip_id"], params={"opacity": 0.5})
    _, faded = render(doc, settings(), dirs, "faded")
    half = region_mean(faded["path"], 0.5, 0.55, 0.35, 0.95, 0.65)
    # Mezcla lineal con el negro (Y=16): la parte por encima del negro se reduce a la mitad.
    assert 0.4 < (half - 16) / (inside - 16) < 0.6, (inside, half)


def test_hidden_track_not_rendered(media_files, dirs):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, a = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    doc, _ = edit(doc, op="track.update", track_id=a["track_id"], hidden=True)
    _, report = render(doc, settings(), dirs)
    assert report["ok"] and pixel(report["path"], 0.05, 0.5, 0.5) < 30  # sin destello: la pista no se dibuja


def test_clip_and_track_volume_change_loudness(media_files, dirs):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, a = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    _, base = render(doc, settings(), dirs, "base")
    doc, _ = edit(doc, op="clip.update", clip_id=a["clip_id"], params={"volume_db": -10})
    doc, _ = edit(doc, op="track.update", track_id=a["track_id"], volume_db=-10)
    _, quiet = render(doc, settings(), dirs, "quiet")
    delta = rms_db(base["path"]) - rms_db(quiet["path"])
    assert 18 < delta < 22, f"se esperaba una bajada de 20 dB, fue {delta:.1f} dB"


def test_audio_track_clip_is_mixed_at_its_position(media_files, dirs):
    """Un clip de audio colocado a 2 s suena a los 2 s (adelay exacto)."""
    doc, ids = make_doc(media_files, ["frame.png", "tone.wav"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["frame.png"], start=0, duration=4 * SEC)
    doc, _ = edit(doc, op="clip.add", media_id=ids["tone.wav"], start=2 * SEC)
    _, report = render(doc, settings(), dirs)
    assert report["ok"] and report["audio"]
    beeps = beep_times(report["path"], stream_start(report["path"], "audio"))
    assert len(beeps) == 1 and abs(beeps[0] - 2.0) < 0.03, beeps


def test_muted_and_solo_tracks_in_plan(media_files):
    doc, ids = make_doc(media_files, ["sync.mp4", "tone.wav"])
    doc, a = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    doc, b = edit(doc, op="clip.add", media_id=ids["tone.wav"], start=0)
    assert build_plan(doc, settings()).summary["audio_clips"] == 2
    muted, _ = edit(doc, op="track.update", track_id=a["track_id"], muted=True)
    assert build_plan(muted, settings()).summary["audio_clips"] == 1
    solo, _ = edit(doc, op="track.update", track_id=b["track_id"], solo=True)
    assert build_plan(solo, settings()).summary["audio_clips"] == 1
    silent, _ = edit(muted, op="track.update", track_id=b["track_id"], muted=True)
    assert not build_plan(silent, settings()).has_audio
    nomute, _ = edit(doc, op="clip.update", clip_id=a["clip_id"], params={"mute_audio": True})
    assert build_plan(nomute, settings()).summary["audio_clips"] == 1


def test_export_without_audio_has_no_audio_stream(media_files, dirs):
    doc, ids = make_doc(media_files, ["frame.png"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["frame.png"], start=0, duration=2 * SEC)
    _, report = render(doc, settings(), dirs)
    assert report["ok"] and report["audio"] is None


# ---- Errores, espacio, cancelación y verificación ----------------------------------------------------


def test_empty_timeline_rejected(media_files):
    doc, _ = make_doc(media_files, ["sync.mp4"])
    with pytest.raises(VeditError) as exc:
        build_plan(doc, settings())
    assert exc.value.code == "render.empty"


def test_missing_media_rejected(media_files, tmp_path):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    doc["media"][0]["path"] = str(tmp_path / "desaparecido.mp4")
    with pytest.raises(VeditError) as exc:
        build_plan(doc, settings())
    assert exc.value.code == "render.media_missing" and "desaparecido.mp4" in exc.value.user_message


def test_insufficient_space_rejected_before_rendering(media_files, dirs):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=4 * SEC)
    plan = build_plan(doc, settings(width=1920, height=1080))
    assert estimate_bytes(plan) > 0
    with pytest.raises(VeditError) as exc:
        run_export(plan, dirs[0], dirs[1], "x", free=lambda _p: 100 * 2**20)
    assert exc.value.code == "render.no_space" and "GB" in exc.value.user_message
    assert not list(dirs[0].glob("*")), "no debe crearse ningún archivo"
    check_space(plan, dirs[0], free=lambda _p: 50 * 2**30)  # con espacio, pasa


def test_cancel_cleans_partial_files_and_temp(media_files, dirs):
    doc, ids = make_doc(media_files, ["long_720p.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["long_720p.mp4"], start=0)
    plan = build_plan(doc, settings(width=3840, height=2160, quality="high"))
    procs: list[subprocess.Popen] = []
    started = threading.Event()

    def killer():
        started.wait(60)
        procs[0].kill()

    threading.Thread(target=killer, daemon=True).start()
    with pytest.raises(VeditError):
        run_export(
            plan,
            dirs[0],
            dirs[1],
            "cancelada",
            progress=lambda f: started.set() if f > 0.01 else None,
            on_process=procs.append,
        )
    assert not list(dirs[0].glob("*")), list(dirs[0].glob("*"))
    assert not list(dirs[1].glob("*")), "no deben quedar scripts de filtros temporales"


def test_verification_detects_wrong_output(media_files, dirs):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    plan, report = render(doc, settings(), dirs)
    good = verify_output(report_path := __import__("pathlib").Path(report["path"]), plan)
    assert good["ok"]
    plan.width, plan.height = 1280, 720  # el plan afirma otra cosa
    bad = verify_output(report_path, plan)
    assert not bad["ok"] and "Dimensiones" in bad["problems"][0]
    plan.width, plan.height, plan.duration_flicks = 640, 480, 5 * SEC
    assert any("Duración" in p for p in verify_output(report_path, plan)["problems"])


def test_corrupted_output_fails_verification(media_files, dirs, tmp_path):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    plan, report = render(doc, settings(), dirs)
    data = bytearray(open(report["path"], "rb").read())
    for i in range(len(data) // 2, len(data) // 2 + 4000):
        data[i] = 0
    broken = tmp_path / "roto.mp4"
    broken.write_bytes(bytes(data))
    result = verify_output(broken, plan)
    assert not result["ok"] and any("decodificar" in p for p in result["problems"])


def test_unique_export_names(tmp_path):
    (tmp_path / "video.mp4").write_bytes(b"x")
    assert unique_path(tmp_path, "video").name == "video (2).mp4"
    assert unique_path(tmp_path, "a<b>:c?").name == "a_b_c_.mp4"
    assert unique_path(tmp_path, "   ").name == "exportacion.mp4"


def test_profiles_load_and_validate():
    from vedit_core.paths import get_paths

    profiles = load_profiles(get_paths().config / "export-profiles")
    assert {p["id"] for p in profiles} >= {"youtube-1080p", "vertical-1080x1920", "square-1080", "uhd-2160p"}
    uhd = next(p for p in profiles if p["id"] == "uhd-2160p")
    assert (uhd["width"], uhd["height"]) == (3840, 2160)
    assert ExportSettings.from_profile(uhd, fps=None, encoder="hevc_nvenc").encoder == "hevc_nvenc"
    with pytest.raises(VeditError):
        ExportSettings.from_profile(uhd, encoder="mpeg2")


def test_fps_override_resamples_by_timestamp(media_files, dirs):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=3 * SEC)
    _, report = render(doc, settings(fps=Fraction(60)), dirs)
    assert report["ok"] and report["video"]["fps"] == "60/1"
    flashes = flash_times(report["path"], 60, stream_start(report["path"], "video"))
    assert [round(f, 2) for f in flashes] == [0.0, 1.0, 2.0]
