"""Operaciones de la línea de tiempo: reglas, mapeo de tiempos y propiedad de deshacer."""

import copy
import itertools
import random
from fractions import Fraction

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from vedit_core import timebase as tb
from vedit_core.jsonpatch import apply_patch
from vedit_engine.timeline import (
    TimelineError,
    apply_edit,
    clips_at,
    locate_source,
    removed_ranges,
    source_to_timeline,
    timeline_end,
    timeline_to_source,
    validate_semantics,
)

SEC = tb.FLICKS_PER_SECOND
FPS30 = {"num": 30, "den": 1}
FRAME = tb.frames_to_flicks(1, Fraction(30))


def _media(id_, kind="video", seconds=10.0, fps=FPS30, w=1280, h=720, rotation=0):
    probe = {
        "kind": kind,
        "container": "mp4",
        "size_bytes": 1,
        "duration": int(seconds * SEC),
        "video": None,
        "audio": {"codec": "aac", "channels": 2, "sample_rate": 48000},
        "needs_proxy": False,
        "proxy_reason": None,
    }
    if kind != "audio":
        probe["video"] = {
            "codec": "h264",
            "width": w,
            "height": h,
            "pix_fmt": "yuv420p",
            "fps": fps,
            "rotation": rotation,
        }
    m = {"id": id_, "path": f"D:/{id_}.mp4", "kind": kind, "fingerprint": id_, "probe": probe, "origin": "user"}
    if kind != "image":
        m["duration"] = int(seconds * SEC)
    return m


def _doc(*media):
    return {
        "schema_version": 4,
        "id": "p",
        "name": "T",
        "created_at": "2026-10-20T00:00:00+00:00",
        "settings": {"width": 1920, "height": 1080, "fps": FPS30, "sample_rate": 48000},
        "media": list(media) or [_media("v1"), _media("a1", "audio"), _media("i1", "image")],
        "timeline": {"tracks": []},
        "captions": [],
    }


class Editor:
    """Pequeño ayudante: aplica ediciones sucesivas con ids deterministas."""

    def __init__(self, doc=None):
        self.doc = doc or _doc()
        self._ids = (f"id{i}" for i in itertools.count(1))
        self.history = []

    def do(self, **edit):
        result = apply_edit(self.doc, edit, ids=lambda: next(self._ids))
        self.doc, inverse = apply_patch(self.doc, result.patch)
        self.history.append(inverse)
        return result

    def undo(self):
        self.doc, _ = apply_patch(self.doc, self.history.pop())

    def clips(self, track_id):
        return next(t for t in self.doc["timeline"]["tracks"] if t["id"] == track_id)["clips"]


def _ed_with_clip(start=0, seconds=4.0):
    ed = Editor()
    r = ed.do(op="clip.add", media_id="v1", start=start, duration=int(seconds * SEC))
    return ed, r.info["track_id"], r.info["clip_id"]


# ---- Añadir clips y pistas --------------------------------------------------------------------------


def test_first_clip_creates_track_and_adopts_media_settings():
    ed = Editor(_doc(_media("v1", fps={"num": 25, "den": 1}, w=1280, h=720), _media("a1", "audio")))
    r = ed.do(op="clip.add", media_id="v1", start=0)
    assert ed.doc["settings"]["fps"] == {"num": 25, "den": 1} and ed.doc["settings"]["width"] == 1280
    tracks = ed.doc["timeline"]["tracks"]
    assert [t["kind"] for t in tracks] == ["video"] and tracks[0]["name"] == "Video 1"
    clip = tracks[0]["clips"][0]
    assert clip["duration"] == 10 * SEC and clip["id"] == r.info["clip_id"]
    # Una patch: ajustes + pista. Y deshacer lo devuelve todo.
    ed.undo()
    assert ed.doc["settings"]["fps"] == FPS30 and ed.doc["timeline"]["tracks"] == []


def test_vertical_phone_video_swaps_dimensions():
    ed = Editor(_doc(_media("v1", w=1920, h=1080, rotation=90)))
    ed.do(op="clip.add", media_id="v1", start=0)
    assert (ed.doc["settings"]["width"], ed.doc["settings"]["height"]) == (1080, 1920)


def test_second_clip_does_not_change_settings():
    ed = Editor(_doc(_media("v1"), _media("v2", fps={"num": 24, "den": 1}, w=640, h=360)))
    ed.do(op="clip.add", media_id="v1", start=0, duration=2 * SEC)
    ed.do(op="clip.add", media_id="v2", start=5 * SEC, duration=2 * SEC)
    assert ed.doc["settings"]["fps"] == FPS30


def test_audio_goes_to_audio_track_image_to_video_track():
    ed = Editor()
    ed.do(op="clip.add", media_id="v1", start=0, duration=2 * SEC)
    a = ed.do(op="clip.add", media_id="a1", start=0)
    i = ed.do(op="clip.add", media_id="i1", start=3 * SEC)
    kinds = {t["id"]: t["kind"] for t in ed.doc["timeline"]["tracks"]}
    assert kinds[a.info["track_id"]] == "audio"
    assert kinds[i.info["track_id"]] == "video"
    assert next(iter(ed.clips(i.info["track_id"])))["duration"] >= 2 * SEC


def test_image_default_duration_and_on_grid():
    ed = Editor()
    r = ed.do(op="clip.add", media_id="i1", start=0)
    clip = ed.clips(r.info["track_id"])[0]
    assert clip["duration"] == 5 * SEC and clip["source_in"] == 0


def test_add_overlap_is_rejected_but_auto_track_creates_new_one():
    ed, track, _ = _ed_with_clip()
    with pytest.raises(TimelineError) as exc:
        ed.do(op="clip.add", media_id="v1", start=SEC, duration=SEC, track_id=track)
    assert exc.value.code == "timeline.overlap"
    r = ed.do(op="clip.add", media_id="v1", start=SEC, duration=SEC)  # auto: nueva pista encima
    assert r.info["track_id"] != track
    assert ed.doc["timeline"]["tracks"][0]["id"] == r.info["track_id"], "las pistas de vídeo nuevas van arriba"


def test_incompatible_media_rejected():
    ed, track, _ = _ed_with_clip()
    with pytest.raises(TimelineError) as exc:
        ed.do(op="clip.add", media_id="a1", start=9 * SEC, track_id=track)
    assert exc.value.code == "timeline.incompatible"


def test_clip_cannot_exceed_media():
    ed = Editor()
    with pytest.raises(TimelineError) as exc:
        ed.do(op="clip.add", media_id="v1", start=0, source_in=8 * SEC, duration=5 * SEC)
    assert exc.value.code == "timeline.out_of_media"


def test_times_snap_to_frame_grid():
    ed = Editor()
    r = ed.do(op="clip.add", media_id="v1", start=SEC // 2 + 1234, duration=SEC + 777)
    clip = ed.clips(r.info["track_id"])[0]
    assert clip["timeline_start"] % FRAME == 0 and clip["duration"] % FRAME == 0


# ---- Mover, recortar, dividir, borrar ---------------------------------------------------------------


def test_move_and_overlap_rules():
    ed, track, clip = _ed_with_clip(seconds=2)
    other = ed.do(op="clip.add", media_id="v1", start=5 * SEC, duration=2 * SEC, track_id=track).info["clip_id"]
    ed.do(op="clip.move", clip_id=clip, start=3 * SEC)
    assert ed.clips(track)[0]["timeline_start"] == 3 * SEC
    with pytest.raises(TimelineError) as exc:
        ed.do(op="clip.move", clip_id=clip, start=4 * SEC)
    assert exc.value.code == "timeline.overlap"
    ed.do(op="clip.move", items=[{"clip_id": clip, "start": 10 * SEC}, {"clip_id": other, "start": 12 * SEC}])
    assert [c["timeline_start"] for c in ed.clips(track)] == [10 * SEC, 12 * SEC]


def test_move_between_tracks_checks_kind():
    ed = Editor()
    v = ed.do(op="clip.add", media_id="v1", start=0, duration=2 * SEC)
    a = ed.do(op="clip.add", media_id="a1", start=0, duration=2 * SEC)
    with pytest.raises(TimelineError):
        ed.do(op="clip.move", clip_id=v.info["clip_id"], start=0, track_id=a.info["track_id"])
    v2 = ed.do(op="track.add", kind="video").info["track_id"]
    ed.do(op="clip.move", clip_id=v.info["clip_id"], start=SEC, track_id=v2)
    assert ed.clips(v2)[0]["timeline_start"] == SEC and ed.clips(v.info["track_id"]) == []


def test_trim_start_adjusts_source_and_end_adjusts_duration():
    ed, track, clip = _ed_with_clip(start=2 * SEC, seconds=4)
    ed.do(op="clip.trim", clip_id=clip, edge="start", time=3 * SEC)
    c = ed.clips(track)[0]
    assert (c["timeline_start"], c["source_in"], c["duration"]) == (3 * SEC, SEC, 3 * SEC)
    ed.do(op="clip.trim", clip_id=clip, edge="end", time=5 * SEC)
    assert ed.clips(track)[0]["duration"] == 2 * SEC
    # Extender de nuevo el final recupera el material (el medio lo tiene)
    ed.do(op="clip.trim", clip_id=clip, edge="end", time=9 * SEC)
    assert ed.clips(track)[0]["duration"] == 6 * SEC


@pytest.mark.parametrize(
    "edge,time,code",
    [
        ("start", 6 * SEC, "timeline.bad_duration"),  # deja menos de un fotograma
        ("end", 2 * SEC, "timeline.bad_duration"),
        ("end", 13 * SEC, "timeline.out_of_media"),  # el medio solo dura 10 s
        ("start", 0, "timeline.out_of_media"),  # source_in quedaría negativo (source_in=0 + delta=-2s)
    ],
)
def test_trim_limits(edge, time, code):
    ed, _, clip = _ed_with_clip(start=2 * SEC, seconds=4)
    with pytest.raises(TimelineError) as exc:
        ed.do(op="clip.trim", clip_id=clip, edge=edge, time=time)
    assert exc.value.code == code


def test_trim_cannot_overlap_neighbour():
    ed, track, clip = _ed_with_clip(seconds=2)
    ed.do(op="clip.add", media_id="v1", start=3 * SEC, duration=2 * SEC, track_id=track)
    with pytest.raises(TimelineError) as exc:
        ed.do(op="clip.trim", clip_id=clip, edge="end", time=4 * SEC)
    assert exc.value.code == "timeline.overlap"


def test_split_preserves_content_and_splits_fades():
    ed, track, clip = _ed_with_clip(start=SEC, seconds=4)
    ed.do(op="clip.update", clip_id=clip, params={"fade_in": SEC // 2, "fade_out": SEC // 2, "volume_db": -6})
    r = ed.do(op="clip.split", clip_id=clip, time=3 * SEC)
    left, right = ed.clips(track)
    assert (left["timeline_start"], left["duration"], left["source_in"]) == (SEC, 2 * SEC, 0)
    assert (right["timeline_start"], right["duration"], right["source_in"]) == (3 * SEC, 2 * SEC, 2 * SEC)
    assert right["id"] == r.info["clip_ids"][0]
    assert left["params"] == {"fade_in": SEC // 2, "volume_db": -6}
    assert right["params"] == {"fade_out": SEC // 2, "volume_db": -6}
    # Lo que se ve en cada instante no cambia por dividir
    for t in (SEC, 2 * SEC, 3 * SEC, 4 * SEC, 5 * SEC - FRAME):
        ((_, c),) = [(tr, c) for tr, c in clips_at(ed.doc, t)]
        assert timeline_to_source(c, t) == t - SEC


def test_split_at_playhead_hits_all_unlocked_tracks():
    ed = Editor()
    v = ed.do(op="clip.add", media_id="v1", start=0, duration=4 * SEC)
    a = ed.do(op="clip.add", media_id="a1", start=0, duration=4 * SEC)
    ed.do(op="track.update", track_id=a.info["track_id"], locked=True)
    r = ed.do(op="clip.split", time=2 * SEC)
    assert len(r.info["clip_ids"]) == 1 and len(ed.clips(v.info["track_id"])) == 2
    assert len(ed.clips(a.info["track_id"])) == 1


@pytest.mark.parametrize("t", [0, FRAME // 2, 4 * SEC, 5 * SEC, 4 * SEC - FRAME // 4])
def test_split_outside_or_on_edge_rejected(t):
    ed, _, clip = _ed_with_clip(seconds=4)
    with pytest.raises(TimelineError):
        ed.do(op="clip.split", clip_id=clip, time=t)


def test_delete_and_ripple_only_affects_same_track():
    ed = Editor()
    t1 = ed.do(op="clip.add", media_id="v1", start=0, duration=2 * SEC).info["track_id"]
    c2 = ed.do(op="clip.add", media_id="v1", start=3 * SEC, duration=2 * SEC, track_id=t1).info["clip_id"]
    c3 = ed.do(op="clip.add", media_id="v1", start=6 * SEC, duration=2 * SEC, track_id=t1).info["clip_id"]
    other = ed.do(op="clip.add", media_id="a1", start=6 * SEC, duration=2 * SEC).info["track_id"]
    ed.do(op="clip.delete", clip_ids=[c2], ripple=True)
    assert [c["timeline_start"] for c in ed.clips(t1)] == [0, 4 * SEC]
    assert ed.clips(other)[0]["timeline_start"] == 6 * SEC
    ed.do(op="clip.delete", clip_ids=[c3])
    assert len(ed.clips(t1)) == 1


def _two_track_ed():
    ed = Editor()
    v = ed.do(op="clip.add", media_id="v1", start=0, duration=10 * SEC).info["track_id"]
    a = ed.do(op="clip.add", media_id="a1", start=0, duration=10 * SEC).info["track_id"]
    return ed, v, a


def test_remove_ranges_cuts_all_tracks_and_closes_gaps():
    ed, v, a = _two_track_ed()
    before = copy.deepcopy(ed.doc)
    r = ed.do(
        op="timeline.remove_ranges", ranges=[{"start": 2 * SEC, "end": 3 * SEC}, {"start": 6 * SEC, "end": 8 * SEC}]
    )
    assert r.info["removed_flicks"] == 3 * SEC
    for track in (v, a):
        got = [(c["timeline_start"], c["duration"], c["source_in"]) for c in ed.clips(track)]
        assert got == [(0, 2 * SEC, 0), (2 * SEC, 3 * SEC, 3 * SEC), (5 * SEC, 2 * SEC, 8 * SEC)]
    assert timeline_end(ed.doc) == 7 * SEC
    assert len({c["id"] for t in (v, a) for c in ed.clips(t)}) == 6
    # Lo que queda en el montaje es exactamente el material no quitado
    assert removed_ranges(ed.doc, "v1") == [(2 * SEC, 3 * SEC), (6 * SEC, 8 * SEC)]
    ed.undo()
    assert ed.doc == before  # una sola operación deshacible


def test_remove_ranges_without_ripple_leaves_gaps_and_merges_overlaps():
    ed, v, _ = _two_track_ed()
    ed.do(
        op="timeline.remove_ranges",
        ranges=[{"start": 2 * SEC, "end": 4 * SEC}, {"start": 3 * SEC, "end": 5 * SEC}],
        ripple=False,
    )
    assert [(c["timeline_start"], c["duration"]) for c in ed.clips(v)] == [(0, 2 * SEC), (5 * SEC, 5 * SEC)]


def test_remove_ranges_at_edges_and_whole_clip():
    ed, v, a = _two_track_ed()
    ed.do(op="timeline.remove_ranges", ranges=[{"start": 0, "end": SEC}, {"start": 9 * SEC, "end": 10 * SEC}])
    (c,) = ed.clips(v)
    assert (c["timeline_start"], c["duration"], c["source_in"]) == (0, 8 * SEC, SEC)
    ed.do(op="timeline.remove_ranges", ranges=[{"start": 0, "end": 8 * SEC}])
    assert ed.clips(v) == [] and ed.clips(a) == []


def test_remove_ranges_moves_later_clips_and_splits_fades():
    ed = Editor()
    t = ed.do(op="clip.add", media_id="v1", start=0, duration=4 * SEC).info["track_id"]
    c1 = ed.clips(t)[0]["id"]
    ed.do(op="clip.update", clip_id=c1, params={"fade_in": SEC // 2, "fade_out": SEC // 2})
    ed.do(op="clip.add", media_id="v1", start=6 * SEC, duration=2 * SEC, track_id=t)
    ed.do(op="timeline.remove_ranges", ranges=[{"start": SEC, "end": 2 * SEC}])
    first, second, later = ed.clips(t)
    assert first["params"] == {"fade_in": SEC // 2} and second["params"] == {"fade_out": SEC // 2}
    assert (later["timeline_start"], later["duration"]) == (5 * SEC, 2 * SEC)


def test_remove_ranges_snaps_to_frames_and_validates():
    ed, v, _ = _two_track_ed()
    ed.do(op="timeline.remove_ranges", ranges=[{"start": 2 * SEC + FRAME // 3, "end": 3 * SEC + FRAME // 3}])
    assert all(c["timeline_start"] % FRAME == 0 and c["duration"] % FRAME == 0 for c in ed.clips(v))
    for bad in ([], [{"start": SEC, "end": SEC}], [{"start": -1, "end": SEC}], [{"start": 20 * SEC, "end": 21 * SEC}]):
        with pytest.raises(TimelineError):
            ed.do(op="timeline.remove_ranges", ranges=bad)


def test_remove_ranges_refuses_locked_track_to_keep_sync():
    ed, v, a = _two_track_ed()
    ed.do(op="track.update", track_id=a, locked=True)
    with pytest.raises(TimelineError) as exc:
        ed.do(op="timeline.remove_ranges", ranges=[{"start": SEC, "end": 2 * SEC}])
    assert exc.value.code == "timeline.track_locked"
    assert len(ed.clips(v)) == 1


@settings(max_examples=40, deadline=None)
@given(
    cuts=st.lists(st.tuples(st.integers(0, 90), st.integers(1, 15)), min_size=1, max_size=6),
    ripple=st.booleans(),
)
def test_remove_ranges_property_keeps_sync_and_undoes(cuts, ripple):
    ed, v, a = _two_track_ed()
    before = copy.deepcopy(ed.doc)
    ranges = [{"start": s * SEC // 10, "end": (s + d) * SEC // 10} for s, d in cuts]
    try:
        ed.do(op="timeline.remove_ranges", ranges=ranges, ripple=ripple)
    except TimelineError:
        return
    validate_semantics(ed.doc)
    # Audio y video quedan idénticos entre sí (misma estructura de cortes)
    strip = lambda cs: [(c["timeline_start"], c["duration"], c["source_in"]) for c in cs]  # noqa: E731
    assert strip(ed.clips(v)) == strip(ed.clips(a))
    ed.undo()
    assert ed.doc == before


def test_locked_track_blocks_edits_but_can_be_unlocked():
    ed, track, clip = _ed_with_clip()
    ed.do(op="track.update", track_id=track, locked=True)
    for edit in (
        {"op": "clip.move", "clip_id": clip, "start": SEC},
        {"op": "clip.delete", "clip_ids": [clip]},
        {"op": "clip.split", "clip_ids": [clip], "time": 2 * SEC},
        {"op": "clip.update", "clip_id": clip, "params": {"volume_db": 3}},
        {"op": "track.remove", "track_id": track},
    ):
        with pytest.raises(TimelineError) as exc:
            ed.do(**edit)
        assert exc.value.code == "timeline.track_locked"
    ed.do(op="track.update", track_id=track, locked=False)
    ed.do(op="clip.move", clip_id=clip, start=SEC)


# ---- Parámetros, pistas y ajustes -------------------------------------------------------------------


def test_clip_params_validated_and_resettable():
    ed, track, clip = _ed_with_clip()
    ed.do(op="clip.update", clip_id=clip, params={"volume_db": -12.5, "opacity": 0.5, "mute_audio": True})
    assert ed.clips(track)[0]["params"] == {"volume_db": -12.5, "opacity": 0.5, "mute_audio": True}
    ed.do(op="clip.update", clip_id=clip, params={"opacity": None})
    assert "opacity" not in ed.clips(track)[0]["params"]
    for bad in ({"volume_db": 99}, {"opacity": 2}, {"mute_audio": 1}, {"nope": 1}, {"scale": "grande"}):
        with pytest.raises(TimelineError) as exc:
            ed.do(op="clip.update", clip_id=clip, params=bad)
        assert exc.value.code == "timeline.bad_param"


def test_track_update_move_remove():
    ed = Editor()
    a = ed.do(op="track.add", kind="audio").info["track_id"]
    b = ed.do(op="track.add", kind="music").info["track_id"]
    assert [t["name"] for t in ed.doc["timeline"]["tracks"]] == ["Audio 1", "Música 1"]
    ed.do(op="track.update", track_id=a, name="Entrevista", volume_db=-3, muted=True, solo=True)
    track = ed.doc["timeline"]["tracks"][0]
    assert (track["name"], track["volume_db"], track["muted"], track["solo"]) == ("Entrevista", -3, True, True)
    ed.do(op="track.move", track_id=b, index=0)
    assert ed.doc["timeline"]["tracks"][0]["id"] == b
    ed.do(op="track.remove", track_id=a)
    assert len(ed.doc["timeline"]["tracks"]) == 1
    with pytest.raises(TimelineError):
        ed.do(op="track.update", track_id=b, volume_db=100)
    with pytest.raises(TimelineError):
        ed.do(op="track.add", kind="caption")


def test_fps_change_blocked_when_clips_exist_resolution_allowed():
    ed, _, _ = _ed_with_clip()
    ed.do(op="settings.update", width=1080, height=1920)
    with pytest.raises(TimelineError) as exc:
        ed.do(op="settings.update", fps={"num": 25, "den": 1})
    assert exc.value.code == "timeline.settings_locked"
    empty = Editor()
    empty.do(op="settings.update", fps={"num": 25, "den": 1})
    assert empty.doc["settings"]["fps"] == {"num": 25, "den": 1}


def test_unknown_op_and_no_change():
    ed, track, _ = _ed_with_clip()
    with pytest.raises(TimelineError) as exc:
        ed.do(op="clip.explode")
    assert exc.value.code == "timeline.unknown_op"
    with pytest.raises(TimelineError) as exc:
        ed.do(op="track.update", track_id=track, muted=False)
    assert exc.value.code == "timeline.no_change"


def test_operations_do_not_mutate_input_doc():
    ed, track, clip = _ed_with_clip()
    before = copy.deepcopy(ed.doc)
    apply_edit(ed.doc, {"op": "clip.split", "clip_id": clip, "time": 2 * SEC})
    assert ed.doc == before


# ---- Mapeo de tiempos -------------------------------------------------------------------------------


def test_time_mapping_roundtrip_with_cut():
    """Montaje: origen 0–2 s, se elimina 2–5 s y sigue 5–8 s en la línea de tiempo desde 2 s."""
    ed, track, clip = _ed_with_clip(seconds=8)
    ed.do(op="clip.split", clip_id=clip, time=2 * SEC)
    right = ed.clips(track)[1]["id"]
    ed.do(op="clip.split", clip_id=right, time=5 * SEC)
    middle = ed.clips(track)[1]["id"]
    ed.do(op="clip.delete", clip_ids=[middle], ripple=True)
    clips = ed.clips(track)
    assert [(c["timeline_start"], c["source_in"], c["duration"]) for c in clips] == [
        (0, 0, 2 * SEC),
        (2 * SEC, 5 * SEC, 3 * SEC),
    ]
    assert timeline_end(ed.doc) == 5 * SEC
    assert source_to_timeline(clips[1], 6 * SEC) == 3 * SEC
    assert source_to_timeline(clips[1], 3 * SEC) is None  # eliminado
    assert [t for _, t in locate_source(ed.doc, "v1", 7 * SEC)] == [4 * SEC]
    assert locate_source(ed.doc, "v1", 3 * SEC) == []
    assert removed_ranges(ed.doc, "v1") == [(2 * SEC, 5 * SEC), (8 * SEC, 10 * SEC)]
    for t in range(0, 5 * SEC, SEC // 3):
        ((_, c),) = clips_at(ed.doc, t)
        assert source_to_timeline(c, timeline_to_source(c, t)) == t
    with pytest.raises(ValueError):
        timeline_to_source(clips[0], 2 * SEC)


# ---- Propiedad: deshacer todo restaura el documento -------------------------------------------------


def _random_edit(ed: Editor, rng: random.Random):
    tracks = ed.doc["timeline"]["tracks"]
    clips = [(t, c) for t in tracks for c in t["clips"]]
    media = ["v1", "a1", "i1"]
    choice = rng.choice(["add", "add", "move", "trim", "split", "delete", "update", "track", "tupdate"])
    t = rng.randrange(0, 20 * 30) * FRAME
    if choice == "add":
        return {
            "op": "clip.add",
            "media_id": rng.choice(media),
            "start": t,
            "duration": rng.randrange(1, 90) * FRAME,
            "source_in": rng.randrange(0, 60) * FRAME,
        }
    if choice == "track":
        return {
            "op": rng.choice(["track.add", "track.add", "track.move"]),
            "kind": rng.choice(["video", "audio"]),
            "track_id": rng.choice(tracks)["id"] if tracks else "x",
            "index": rng.randrange(0, 4),
        }
    if not clips:
        return {"op": "track.add", "kind": "audio"}
    track, clip = rng.choice(clips)
    return {
        "move": {"op": "clip.move", "clip_id": clip["id"], "start": t},
        "trim": {"op": "clip.trim", "clip_id": clip["id"], "edge": rng.choice(["start", "end"]), "time": t},
        "split": {"op": "clip.split", "clip_id": clip["id"], "time": t},
        "delete": {"op": "clip.delete", "clip_ids": [clip["id"]], "ripple": rng.random() < 0.5},
        "update": {"op": "clip.update", "clip_id": clip["id"], "params": {"volume_db": rng.randrange(-20, 6)}},
        "tupdate": {"op": "track.update", "track_id": track["id"], "muted": rng.random() < 0.5},
    }[choice]


def test_random_edit_generator_is_not_vacuous():
    """El generador de la prueba de propiedades debe producir ediciones válidas de todos los tipos."""
    rng, ed, kinds = random.Random(1234), Editor(), set()
    for _ in range(300):
        edit = _random_edit(ed, rng)
        try:
            ed.do(**edit)
            kinds.add(edit["op"])
        except TimelineError:
            pass
    assert len(ed.history) >= 60
    assert {"clip.add", "clip.move", "clip.trim", "clip.split", "clip.delete", "clip.update", "track.update"} <= kinds


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(min_value=0, max_value=10**9), steps=st.integers(min_value=1, max_value=40))
def test_undo_all_random_edits_restores_document_and_stays_valid(seed, steps):
    rng = random.Random(seed)
    ed = Editor()
    initial = copy.deepcopy(ed.doc)
    applied = 0
    for _ in range(steps):
        try:
            ed.do(**_random_edit(ed, rng))
            applied += 1
        except TimelineError:
            continue  # operación rechazada: el documento no debe haber cambiado
        validate_semantics(ed.doc)  # cada estado intermedio es válido
    for _ in range(applied):
        ed.undo()
    assert ed.doc == initial
