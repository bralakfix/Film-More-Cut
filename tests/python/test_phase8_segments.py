"""Fase 8: exportación por segmentos con caché (puntos de corte seguros, equivalencia con la exportación de una vez,
caché por contenido, subtítulos grabados, sonoridad y cancelación)."""

import threading

import numpy as np
import pytest
from timeline_helpers import SEC, beep_times, edit, flash_times, make_doc, stream_start

from vedit_core.errors import VeditError
from vedit_engine.cache import ContentCache
from vedit_engine.media import ffmpeg
from vedit_engine.render import (
    ExportSettings,
    build_plan,
    plan_segments,
    run_export,
    run_segmented_export,
    should_segment,
)
from vedit_engine.render.segments import cut_candidates, segment_document

pytestmark = pytest.mark.integration


def settings(**kw) -> ExportSettings:
    base = {"width": 320, "height": 240, "fps": None, "encoder": "libx264", "quality": "low", "fit": "contain"}
    return ExportSettings(**{**base, **kw})


@pytest.fixture
def dirs(tmp_path):
    return tmp_path / "exports", tmp_path / "temp", ContentCache(tmp_path / "cache" / "render")


@pytest.fixture
def doc12(media_files):
    """Doce segundos: seis clips de 2 s de sync.mp4 (flash y pitido cada segundo), uno tras otro."""
    doc, ids = make_doc(media_files, ["sync.mp4", "tone.wav"])
    for k, source in enumerate((0, 2, 4, 6, 1, 3)):  # cada trozo distinto: dos trozos iguales compartirían la caché
        doc, _ = edit(
            doc, op="clip.add", media_id=ids["sync.mp4"], start=k * 2 * SEC, source_in=source * SEC, duration=2 * SEC
        )
    return doc


def segmented(doc, st, dirs, name="seg", **kw):
    cache = kw.pop("cache", dirs[2])
    segs = kw.pop("segments", None) or plan_segments(doc, st, min_s=3, target_s=5)
    return run_segmented_export(doc, st, segs, dirs[0], dirs[1], name, cache, **kw)


def gray_frames(path, w=80, h=60):
    import subprocess

    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-i", str(path), "-an", "-vf", f"scale={w}:{h},format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
        capture_output=True, check=True, timeout=120,
    )  # fmt: skip
    return np.frombuffer(out.stdout, dtype=np.uint8).reshape(-1, h * w).astype(np.int16)


# ---- Puntos de corte seguros -----------------------------------------------------------------------------------------------


def test_segments_are_contiguous_cover_everything_and_respect_the_size_limits(doc12):
    st = settings()
    segs = plan_segments(doc12, st, min_s=3, target_s=5)
    assert [(s.start // SEC, s.end // SEC) for s in segs] == [(0, 4), (4, 8), (8, 12)]
    assert all(a.end == b.start for a, b in zip(segs, segs[1:], strict=False))
    one = plan_segments(doc12, st, min_s=20, target_s=30)
    assert len(one) == 1 and one[0].end == 12 * SEC


def test_a_clip_that_crosses_a_cut_forbids_it(doc12):
    st = settings()
    assert 4 * SEC in cut_candidates(doc12, st)
    ov, _ = edit(doc12, op="track.add", kind="video")
    ov, _ = edit(
        ov,
        op="clip.add",
        media_id=doc12["media"][0]["id"],
        start=3 * SEC,
        source_in=0,
        duration=2 * SEC,
        track_id=ov["timeline"]["tracks"][0]["id"],
    )
    candidates = cut_candidates(ov, st)
    assert 4 * SEC not in candidates and 2 * SEC in candidates and 6 * SEC in candidates


def test_a_transition_forbids_cuts_around_its_join(doc12):
    st = settings()
    third = doc12["timeline"]["tracks"][0]["clips"][2]  # empieza en 4 s
    doc, _ = edit(doc12, op="transition.set", clip_id=third["id"], plugin="builtin.transition.crossfade", duration=SEC)
    candidates = cut_candidates(doc, st)
    assert 4 * SEC not in candidates and 3 * SEC not in candidates
    assert 2 * SEC in candidates and 6 * SEC in candidates


def test_a_subtitle_that_crosses_a_cut_forbids_it_only_when_burning(doc12):
    from test_phase7_feedback import caption_set

    # Un clip en una pista de voz que cruza el corte de los 4 s: su subtítulo también lo cruza (los de una pista de video, no).
    tone = doc12["media"][1]["id"]
    doc, v = edit(doc12, op="track.add", kind="voice")
    doc, _ = edit(
        doc, op="clip.add", media_id=tone, start=int(3.5 * SEC), source_in=0, duration=SEC, track_id=v["track_id"]
    )
    doc, _ = edit(doc, op="captions.set", set=caption_set(tone, [(0.2, "una frase que cruza el corte")]))
    assert 4 * SEC in cut_candidates(doc, settings(subtitles="none"))
    assert 4 * SEC not in cut_candidates(doc, settings(subtitles="burn"))


def test_short_or_off_or_uncut_montages_are_exported_in_one_piece(doc12, media_files):
    assert should_segment(doc12, settings()) is None  # 12 s: «auto» no compensa
    assert should_segment(doc12, settings(segments="off")) is None
    long_doc = doc12
    for k in range(6, 20):
        long_doc, _ = edit(
            long_doc,
            op="clip.add",
            media_id=doc12["media"][0]["id"],
            start=k * 2 * SEC,
            source_in=(k % 4) * SEC,
            duration=2 * SEC,
        )
    assert should_segment(long_doc, settings()) is None  # 40 s: «auto» todavía no parte
    forced = should_segment(long_doc, settings(segments="on"))
    assert forced is not None and len(forced) >= 2
    single, ids = make_doc(media_files, ["sync.mp4"])
    single, _ = edit(single, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=8 * SEC)
    assert should_segment(single, settings(segments="on")) is None  # sin cortes seguros no hay nada que partir


def test_segment_documents_hold_only_their_clips_shifted_to_zero(doc12):
    segs = plan_segments(doc12, settings(), min_s=3, target_s=5)
    sub = segment_document(doc12, segs[1])
    clips = [c for t in sub["timeline"]["tracks"] for c in t["clips"]]
    assert [c["timeline_start"] // SEC for c in clips] == [0, 2] and [c["source_in"] // SEC for c in clips] == [4, 6]


# ---- Equivalencia con la exportación de una vez ----------------------------------------------------------------------------


def test_segmented_output_matches_the_one_pass_export_in_duration_sync_and_pixels(doc12, dirs):
    st = settings()
    whole = run_export(build_plan(doc12, st), dirs[0], dirs[1], "whole")
    seg = segmented(doc12, st, dirs)
    assert whole["ok"] and seg["ok"], seg["problems"]
    assert abs(seg["duration_s"] - whole["duration_s"]) <= 0.025
    assert {k: seg["segments"][k] for k in ("total", "cached", "rendered", "audio_cached")} == {
        "total": 3,
        "cached": 0,
        "rendered": 3,
        "audio_cached": False,
    }
    a, b = gray_frames(whole["path"]), gray_frames(seg["path"])
    assert a.shape == b.shape
    diff = np.abs(a - b).mean(axis=1)
    assert diff.max() < 4.0, f"diferencia media máxima por fotograma: {diff.max():.2f}/255"
    out = seg["path"]
    flashes, beeps = flash_times(out, 30, stream_start(out, "video")), beep_times(out, stream_start(out, "audio"))
    frame = 1 / 30
    assert len(flashes) == 12 and len(beeps) == 12, (len(flashes), len(beeps))
    for i in range(12):
        assert abs(flashes[i] - i) <= frame and abs(beeps[i] - i) <= frame and abs(flashes[i] - beeps[i]) <= frame, (
            i,
            flashes[i],
            beeps[i],
        )
    print("desfase A/V por segmentos (ms):", [round((b - f) * 1000, 1) for b, f in zip(beeps, flashes, strict=True)])


# ---- Caché ------------------------------------------------------------------------------------------------------------------


def test_exporting_again_reuses_every_segment_and_a_small_edit_rebuilds_only_its_segment(doc12, dirs):
    st = settings()
    first = segmented(doc12, st, dirs, "a")
    again = segmented(doc12, st, dirs, "b")
    assert (
        again["segments"]["cached"] == 3 and again["segments"]["rendered"] == 0 and again["segments"]["render_s"] == 0
    )
    assert again["segments"]["audio_cached"] is True  # el audio tampoco cambió
    assert (
        abs(again["loudness"]["achieved_lufs"] - first["loudness"]["achieved_lufs"]) < 0.01
        if "loudness" in first
        else True
    )
    clip = doc12["timeline"]["tracks"][0]["clips"][3]  # empieza en 6 s: segundo segmento (4–8 s)
    edited, _ = edit(doc12, op="clip.update", clip_id=clip["id"], params={"color": {"exposure": -1.0}})
    third = segmented(edited, st, dirs, "c")
    assert third["segments"]["cached"] == 2 and third["segments"]["rendered"] == 1
    assert third["segments"]["audio_cached"] is True  # un cambio de color no toca el audio
    # el resultado con la edición es distinto del original y el sin editar se sigue sirviendo de la caché
    a, c = gray_frames(first["path"]), gray_frames(third["path"])
    changed = np.abs(a - c).mean(axis=1)
    assert changed[: 4 * 30].max() < 1 and changed[4 * 30 : 8 * 30].max() > 3 and changed[8 * 30 :].max() < 1
    assert segmented(doc12, st, dirs, "d")["segments"]["cached"] == 3


def test_the_cache_key_follows_what_matters_and_ignores_what_does_not(doc12, dirs, media_files, tmp_path):
    st = settings()
    segmented(doc12, st, dirs, "a")
    assert segmented(doc12, settings(quality="high"), dirs, "q")["segments"]["rendered"] == 3  # otro codificado
    assert segmented(doc12, settings(width=640, height=480), dirs, "r")["segments"]["rendered"] == 3
    moved = {**doc12, "media": [{**doc12["media"][0], "fingerprint": "otra-huella"}]}
    assert segmented(moved, st, dirs, "m")["segments"]["rendered"] == 3  # el medio cambió
    renamed = {**doc12, "name": "Otro nombre", "comments": [{"id": "x"}]}
    assert segmented(renamed, st, dirs, "n")["segments"]["cached"] == 3  # lo que no se ve no invalida


def test_audio_only_edits_do_not_touch_the_cached_video(doc12, dirs, media_files, tmp_path):
    st = settings()
    segmented(doc12, st, dirs, "a")
    track = doc12["timeline"]["tracks"][0]
    quiet, _ = edit(doc12, op="clip.update", clip_id=track["clips"][1]["id"], params={"volume_db": -12})
    r = segmented(quiet, st, dirs, "b")
    assert r["segments"]["cached"] == 3 and r["ok"]
    assert r["segments"]["audio_cached"] is False  # el volumen sí cambia el audio…
    assert segmented(quiet, st, dirs, "c")["segments"]["audio_cached"] is True  # …y el nuevo audio también se guarda


# ---- Subtítulos grabados, sonoridad, pista de subtítulos ----------------------------------------------------------------------


def test_burned_subtitles_inside_a_segment_are_drawn_where_the_one_pass_export_draws_them(doc12, dirs):
    from test_phase7_feedback import caption_set

    mid = doc12["media"][0]["id"]
    doc, _ = edit(
        doc12,
        op="captions.set",
        set=caption_set(mid, [(0.2, "Hola mundo"), (4.6, "Segundo texto"), (9.0, "Tercera frase")]),
    )
    st = settings(subtitles="burn")
    whole = run_export(build_plan(doc, st), dirs[0], dirs[1], "whole")
    seg = segmented(doc, st, dirs, "seg")
    assert seg["ok"] and seg["segments"]["total"] >= 2
    a, b = gray_frames(whole["path"], 160, 120), gray_frames(seg["path"], 160, 120)
    assert a.shape == b.shape
    assert np.abs(a - b).mean(axis=1).max() < 4.0
    without = run_export(build_plan(doc, settings(subtitles="none")), dirs[0], dirs[1], "none")
    plain = gray_frames(without["path"], 160, 120)
    assert np.abs(b[int(5 * 30)] - plain[int(5 * 30)]).mean() > 0.5  # el texto está en la imagen


def test_loudness_is_normalised_over_the_whole_montage_and_the_subtitle_track_is_kept(doc12, dirs):
    from test_phase7_feedback import caption_set

    mid = doc12["media"][0]["id"]
    doc, _ = edit(doc12, op="captions.set", set=caption_set(mid, [(0.2, "Hola mundo"), (4.6, "Segundo texto")]))
    r = segmented(doc, settings(loudness_lufs=-16.0, subtitles="track", sidecars=("srt",)), dirs, "loud")
    assert r["ok"] and r["loudness"]["within_tolerance"], r["loudness"]
    assert abs(r["loudness"]["achieved_lufs"] + 16.0) <= 1.0
    assert r["subtitles"] and r["sidecars"] and r["sidecars"][0].endswith(".srt")


# ---- Errores y limpieza -----------------------------------------------------------------------------------------------------------


def test_cancelling_leaves_no_partial_files_and_keeps_finished_segments_usable(doc12, dirs):
    st = settings()
    cache = dirs[2]

    def on_process(proc):
        # En cuanto hay un trozo terminado en la caché, el siguiente proceso (el trozo que sigue) se mata a mitad.
        if list(cache.root.rglob("*.mp4")):
            threading.Timer(0.05, proc.kill).start()

    with pytest.raises(VeditError):
        segmented(doc12, st, dirs, "cancel", on_process=on_process)
    exports, temp, _ = dirs
    assert not list(exports.glob("*")) and not list(temp.glob("*"))
    assert list(cache.root.rglob("*.mp4")) and all(not p.name.endswith(".partial") for p in cache.root.rglob("*"))
    ok = segmented(doc12, st, dirs, "retry")
    assert ok["ok"] and ok["segments"]["cached"] >= 1  # lo ya terminado se reutiliza


def test_missing_media_is_reported_before_anything_is_written(doc12, dirs):
    broken = {**doc12, "media": [{**doc12["media"][0], "path": str(dirs[0] / "no-existe.mp4")}]}
    with pytest.raises(VeditError) as exc:
        segmented(broken, settings(), dirs, "x")
    assert exc.value.code == "render.media_missing"
    assert not list(dirs[0].glob("*.partial"))
