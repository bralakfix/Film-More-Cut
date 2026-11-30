"""Fase 10 · exportar en MOV, MKV, WebM y GIF, y solo el audio (WAV, FLAC, MP3, M4A)."""

import pytest
from timeline_helpers import SEC, beep_times, edit, flash_times, make_doc, stream_info

from vedit_core.errors import VeditError
from vedit_engine.render import CONTAINERS, ExportSettings, build_plan, run_export


def _settings(container, **kw):
    base = ExportSettings(320, 240, None, "libx264", "low", "contain")
    return ExportSettings.from_profile(
        {"id": "t", "width": 320, "height": 240, "encoder": "libx264", "quality": "low", "fit": "contain"},
        container=container, **kw,
    ) if container else base  # fmt: skip


def _doc(media_files, seconds=3):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=seconds * SEC)
    return doc


@pytest.mark.integration
@pytest.mark.parametrize(
    ("container", "vcodec", "acodec"),
    [("mov", "h264", "aac"), ("mkv", "h264", "aac"), ("webm", "vp9", "opus"), ("gif", "gif", None)],
)
def test_video_containers(media_files, tmp_path, container, vcodec, acodec):
    report = run_export(build_plan(_doc(media_files), _settings(container)), tmp_path / "x", tmp_path / "t", "out")
    assert report["ok"], report["problems"]
    assert report["path"].endswith(CONTAINERS[container]["ext"])
    assert report["video"]["codec"] == vcodec and (report["video"]["width"], report["video"]["height"]) == (320, 240)
    assert (report["audio"] or {}).get("codec") == acodec
    if acodec:  # imagen y sonido siguen sincronizados
        flashes, beeps = flash_times(report["path"], 30.0), beep_times(report["path"])
        assert len(flashes) == len(beeps) == 3
        assert all(abs(f - b) <= 1 / 30 + 0.025 for f, b in zip(flashes, beeps, strict=True))  # Opus: 20 ms por paquete
    if container == "gif":
        assert report["duration_s"] == pytest.approx(3.0, abs=0.15)


@pytest.mark.integration
@pytest.mark.parametrize(("container", "acodec"), [("wav", "pcm_s16le"), ("flac", "flac"), ("mp3", "mp3"), ("m4a", "aac")])
def test_audio_only(media_files, tmp_path, container, acodec):
    plan = build_plan(_doc(media_files), _settings(container))
    assert not plan.has_video and plan.has_audio
    report = run_export(plan, tmp_path / "x", tmp_path / "t", "audio")
    assert report["ok"], report["problems"]
    assert report["video"] is None and report["audio"]["codec"] == acodec
    assert report["path"].endswith(CONTAINERS[container]["ext"])
    beeps = beep_times(report["path"])
    assert len(beeps) == 3 and all(abs(b - i) < 0.06 for i, b in enumerate(beeps))  # MP3 añade un pequeño retardo
    assert not [s for s in stream_info(report["path"])["streams"] if s["codec_type"] == "video"]


def test_audio_only_without_sound_is_refused(media_files):
    doc, ids = make_doc(media_files, ["frame.png"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["frame.png"], start=0, duration=SEC)
    with pytest.raises(VeditError) as exc:
        build_plan(doc, _settings("wav"))
    assert exc.value.code == "render.no_audio"


@pytest.mark.parametrize(
    ("container", "subtitles", "code"),
    [("gif", "track", "export.bad_subtitles"), ("wav", "burn", "export.bad_subtitles"), ("avi", None, "export.bad_container")],
)
def test_invalid_format_combinations(container, subtitles, code):
    with pytest.raises(VeditError) as exc:
        _settings(container, **({"subtitles": subtitles} if subtitles else {}))
    assert exc.value.code == code


def test_formats_survive_the_job_round_trip_and_skip_segments(media_files, monkeypatch):
    from vedit_engine.render import segments

    st = _settings("mkv", segments="on")
    assert ExportSettings.from_dict(st.to_dict()).container == "mkv"
    monkeypatch.setattr(segments, "plan_segments", lambda doc, settings: ["trozo 1", "trozo 2"])
    doc = _doc(media_files)
    assert segments.should_segment(doc, _settings("mp4", segments="on")) == ["trozo 1", "trozo 2"]
    assert segments.should_segment(doc, st) is None  # los trozos se unen como MP4: otro formato va de una vez
