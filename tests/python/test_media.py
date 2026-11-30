"""Importación y análisis de medios (Fase 1) con archivos reales generados por FFmpeg."""

import json
import subprocess
import threading
from fractions import Fraction

import pytest
from conftest import sha256_file

from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.cache import ContentCache, derived_key, touch_age
from vedit_engine.media import derived, ffmpeg
from vedit_engine.media.probe import fingerprint, probe

pytestmark = pytest.mark.integration

VALID = [
    "clip_h264.mp4",
    "clip_mov.mov",
    "clip_mkv.mkv",
    "clip_hevc_10bit.mp4",
    "tone.wav",
    "tone.mp3",
    "tone.m4a",
    "frame.png",
]


@pytest.mark.parametrize("name", VALID)
def test_probe_matches_generated_properties(name, media_files, fixture_specs):
    spec = fixture_specs[name]
    info = probe(media_files[name])
    assert info["kind"] == spec.kind
    if spec.width:
        assert (info["video"]["width"], info["video"]["height"]) == (spec.width, spec.height)
    if spec.fps:
        fps = info["video"]["fps"]
        assert Fraction(fps["num"], fps["den"]) == tb.parse_rate(spec.fps)
    if spec.duration_s:
        # Tolerancia: un fotograma (vídeo) o el relleno de los códecs de audio (~50 ms).
        tol = tb.frames_to_flicks(1, tb.parse_rate(spec.fps)) if spec.fps else tb.seconds_to_flicks(0.06)
        assert abs(info["duration"] - tb.seconds_to_flicks(spec.duration_s)) <= tol, info["duration"]
    if spec.channels:
        assert info["audio"]["channels"] == spec.channels
        assert info["audio"]["sample_rate"] == spec.sample_rate
    assert info["needs_proxy"] == spec.needs_proxy, info["proxy_reason"]


@pytest.mark.parametrize(
    "name,code",
    [
        ("corrupt.mp4", "media.unreadable"),
        ("empty.mov", "media.empty"),
        ("notes.txt", "media.unreadable"),
    ],
)
def test_invalid_files_give_clear_errors(name, code, media_files):
    with pytest.raises(VeditError) as exc:
        probe(media_files[name])
    assert exc.value.code == code
    assert name in exc.value.user_message


def test_missing_file(tmp_path):
    with pytest.raises(VeditError) as exc:
        probe(tmp_path / "no-existe.mp4")
    assert exc.value.code == "media.not_found"


def test_fingerprint_changes_with_content(tmp_path, media_files):
    copy = tmp_path / "a.wav"
    copy.write_bytes(media_files["tone.wav"].read_bytes())
    before = fingerprint(copy)
    assert before == fingerprint(copy)
    with copy.open("r+b") as f:
        f.seek(100)
        f.write(b"\x00\x01\x02")
    assert fingerprint(copy) != before


@pytest.fixture
def cache(tmp_path):
    return ContentCache(tmp_path / "cache")


def test_thumbnails_cached_second_time(media_files, cache, tmp_path):
    src = media_files["clip_h264.mp4"]
    info, fp = probe(src), fingerprint(src)
    path, meta, cached = derived.thumbnails(src, info, fp, cache, tmp_path / "temp")
    assert not cached and path.stat().st_size > 0
    assert meta == {"count": 10, "tile_width": 120, "tile_height": 90}
    w, h = _image_size(path)
    assert (w, h) == (120 * 10, 90)
    mtime = path.stat().st_mtime_ns
    path2, _, cached2 = derived.thumbnails(src, info, fp, cache, tmp_path / "temp")
    assert cached2 and path2 == path and path.stat().st_size > 0
    assert mtime <= path.stat().st_mtime_ns  # solo se actualiza la marca de uso
    assert not list((tmp_path / "temp").iterdir()), "no deben quedar temporales"


def test_image_thumbnail(media_files, cache, tmp_path):
    src = media_files["frame.png"]
    path, meta, _ = derived.thumbnails(src, probe(src), fingerprint(src), cache, tmp_path / "temp")
    assert meta["count"] == 1 and _image_size(path) == (160, 90)


def test_waveform_has_expected_peaks(media_files, cache, tmp_path):
    src = media_files["tone.wav"]
    info = probe(src)
    path, cached = derived.waveform(src, info, fingerprint(src), cache, tmp_path / "temp")
    data = json.loads(path.read_text())
    assert not cached and data["peaks_per_second"] == 100
    assert abs(len(data["peaks"]) - 100) <= 1  # 1 s de audio
    # Seno de lavfi con amplitud 1/8 en cada canal; la mezcla estéreo→mono de FFmpeg aplica -3 dB (~0.088).
    assert all(abs(p - 0.125 / 2**0.5) < 0.005 for p in data["peaks"])
    assert derived.waveform(src, info, fingerprint(src), cache, tmp_path / "temp")[1] is True


@pytest.mark.parametrize("name", ["clip_mkv.mkv", "clip_hevc_10bit.mp4"])
def test_proxy_is_browser_playable_and_same_duration(name, media_files, cache, tmp_path):
    src = media_files[name]
    info = probe(src)
    original_hash = sha256_file(src)
    progress: list[float] = []
    path, cached = derived.proxy(src, info, fingerprint(src), cache, tmp_path / "temp", "libx264", progress.append)
    assert not cached
    pinfo = probe(path)
    assert pinfo["needs_proxy"] is False, pinfo["proxy_reason"]
    assert pinfo["video"]["codec"] == "h264" and pinfo["video"]["pix_fmt"] == "yuv420p"
    tol = tb.frames_to_flicks(1, Fraction(info["video"]["fps"]["num"], info["video"]["fps"]["den"]))
    assert abs(pinfo["duration"] - info["duration"]) <= tol + tb.seconds_to_flicks(0.05)
    assert progress[-1] == 1.0
    assert sha256_file(src) == original_hash, "el original no debe modificarse"


def test_proxy_cancellation_leaves_nothing(media_files, cache, tmp_path):
    src = media_files["long_720p.mp4"]
    info = probe(src)
    procs: list[subprocess.Popen] = []
    started = threading.Event()

    def on_progress(p):
        if p > 0.05:
            started.set()

    def killer():
        started.wait(30)
        procs[0].kill()

    t = threading.Thread(target=killer)
    t.start()
    with pytest.raises(VeditError):
        derived.proxy(src, info, fingerprint(src), cache, tmp_path / "temp", "libx264", on_progress, procs.append)
    t.join()
    assert not list((tmp_path / "temp").iterdir()), "el temporal debe borrarse al cancelar"
    key = derived_key("proxy", fingerprint(src), derived.proxy_params("libx264"), ffmpeg.version())
    assert cache.get("proxy", key, ".mp4") is None


def test_cache_eviction_lru(tmp_path):
    cache = ContentCache(tmp_path / "c", quota_bytes=2500)
    paths = []
    for i, age in enumerate([300, 200, 100]):
        tmp = tmp_path / f"t{i}"
        tmp.write_bytes(b"x" * 1000)
        p = cache.commit(tmp, "thumbs", f"{i:032d}", ".jpg")
        touch_age(p, age)
        paths.append(p)
    removed = cache.evict()
    assert removed == [paths[0]]  # el más antiguo
    assert cache.usage() == 2000


def _image_size(path):
    out = ffmpeg.run(
        [ffmpeg.find_ffmpeg().ffprobe, "-v", "error", "-show_entries", "stream=width,height", "-of", "json", path]
    ).stdout
    s = json.loads(out)["streams"][0]
    return s["width"], s["height"]
