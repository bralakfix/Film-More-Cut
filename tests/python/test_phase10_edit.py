"""Fase 10 · insertar y sobrescribir, copiar y pegar (clips y atributos), separar el audio y vincular clips."""

import copy
import itertools
import json
import random
import sqlite3
from fractions import Fraction

import pytest

from vedit_backend.projects import migrations
from vedit_backend.projects.store import Project
from vedit_core import timebase as tb
from vedit_core.jsonpatch import apply_patch
from vedit_engine.timeline import TimelineError, apply_edit, validate_semantics

SEC = tb.FLICKS_PER_SECOND
FPS30 = {"num": 30, "den": 1}
FRAME = tb.frames_to_flicks(1, Fraction(30))


def _media(id_, kind="video", seconds=20.0, audio=True):
    probe = {
        "kind": kind, "container": "mp4", "size_bytes": 1, "duration": int(seconds * SEC), "video": None,
        "audio": {"codec": "aac", "channels": 2, "sample_rate": 48000} if audio else None,
        "needs_proxy": False, "proxy_reason": None,
    }  # fmt: skip
    if kind != "audio":
        probe["video"] = {"codec": "h264", "width": 1280, "height": 720, "pix_fmt": "yuv420p", "fps": FPS30, "rotation": 0}
    m = {"id": id_, "path": f"D:/{id_}.mp4", "kind": kind, "fingerprint": id_, "probe": probe, "origin": "user"}
    if kind != "image":
        m["duration"] = int(seconds * SEC)
    return m


def _doc():
    return {
        "schema_version": 4, "id": "p", "name": "T", "created_at": "2026-10-24T00:00:00+00:00",
        "settings": {"width": 1920, "height": 1080, "fps": FPS30, "sample_rate": 48000},
        "media": [_media("v1"), _media("v2"), _media("mute", audio=False), _media("a1", "audio"), _media("i1", "image")],
        "timeline": {"tracks": []}, "captions": [],
    }  # fmt: skip


class Ed:
    def __init__(self):
        self.doc = _doc()
        self._ids = (f"id{i}" for i in itertools.count(1))
        self.history = []

    def do(self, **e):
        result = apply_edit(self.doc, e, ids=lambda: next(self._ids))
        self.doc, inverse = apply_patch(self.doc, result.patch)
        validate_semantics(self.doc)
        self.history.append(inverse)
        return result

    def undo(self):
        self.doc, _ = apply_patch(self.doc, self.history.pop())

    def track(self, kind, n=0):
        return [t for t in self.doc["timeline"]["tracks"] if t["kind"] == kind][n]

    def clip(self, cid):
        return next(c for t in self.doc["timeline"]["tracks"] for c in t["clips"] if c["id"] == cid)

    def spans(self, track):
        return [(c["timeline_start"] // FRAME, (c["timeline_start"] + c["duration"]) // FRAME) for c in track["clips"]]


def _two_clips(ed):
    """Pista de vídeo con v1 en [0, 4 s) y v2 en [4, 8 s)."""
    a = ed.do(op="clip.add", media_id="v1", start=0, duration=4 * SEC).info["clip_id"]
    b = ed.do(op="clip.add", media_id="v2", start=4 * SEC, duration=4 * SEC).info["clip_id"]
    return a, b


# ---- Colocar: normal, insertar, sobrescribir ------------------------------------------------------------------------


def test_a_video_never_lands_on_an_audio_track_by_itself():
    ed = Ed()
    ed.do(op="track.add", kind="audio")
    cid = ed.do(op="clip.add", media_id="v1", start=0, duration=2 * SEC).info["clip_id"]
    assert ed.clip(cid) in ed.track("video")["clips"]
    assert ed.track("audio")["clips"] == []


def test_normal_add_over_a_clip_explains_the_other_modes():
    ed = Ed()
    _two_clips(ed)
    video = ed.track("video")["id"]
    with pytest.raises(TimelineError) as exc:
        ed.do(op="clip.add", media_id="v2", start=2 * SEC, duration=SEC, track_id=video)
    assert exc.value.code == "timeline.overlap" and "insertar" in exc.value.user_message


def test_insert_splits_the_clip_under_the_point_and_shifts_only_that_track():
    ed = Ed()
    _two_clips(ed)
    music = ed.do(op="clip.add", media_id="a1", start=0, duration=10 * SEC).info["track_id"]
    r = ed.do(op="clip.add", media_id="v2", start=2 * SEC, duration=3 * SEC, mode="insert")
    assert r.label.startswith("Insertar")
    assert ed.spans(ed.track("video")) == [(0, 60), (60, 150), (150, 210), (210, 330)]
    first, inserted, rest = ed.track("video")["clips"][:3]
    assert inserted["media_id"] == "v2" and rest["source_in"] == 2 * SEC  # la segunda mitad sigue donde iba
    assert ed.spans(next(t for t in ed.doc["timeline"]["tracks"] if t["id"] == music)) == [(0, 300)]


def test_insert_on_all_tracks_keeps_every_track_in_sync():
    ed = Ed()
    _two_clips(ed)
    ed.do(op="clip.add", media_id="a1", start=0, duration=10 * SEC)
    ed.do(op="clip.add", media_id="v2", start=2 * SEC, duration=3 * SEC, mode="insert", all_tracks=True)
    assert ed.spans(ed.track("audio")) == [(0, 60), (150, 390)]  # la música se parte y deja el hueco


def test_overwrite_replaces_only_the_covered_range():
    ed = Ed()
    a, b = _two_clips(ed)
    ed.do(op="clip.add", media_id="i1", start=3 * SEC, duration=2 * SEC, mode="overwrite")
    assert ed.spans(ed.track("video")) == [(0, 90), (90, 150), (150, 240)]
    assert ed.clip(b)["source_in"] == SEC  # v2 pierde su primer segundo
    assert ed.clip(a)["duration"] == 3 * SEC


# ---- Separar el audio y vínculos ------------------------------------------------------------------------------------


def _detached(ed):
    a, _ = _two_clips(ed)
    ed.do(op="clip.update", clip_id=a, params={"volume_db": -6, "eq_low_db": 3, "fade_in": SEC, "opacity": 0.5})
    ed.do(op="clip.automation.set", clip_id=a, param="volume_db", points=[{"t": 0, "v": -3}, {"t": SEC, "v": 0}])
    audio_id = ed.do(op="clip.detach_audio", clip_ids=[a]).info["clip_ids"][0]
    return a, audio_id


def test_detach_audio_moves_the_sound_settings_and_links_both():
    ed = Ed()
    a, audio_id = _detached(ed)
    video, audio = ed.clip(a), ed.clip(audio_id)
    assert audio in ed.track("audio")["clips"] and audio["media_id"] == "v1"
    assert (audio["timeline_start"], audio["duration"], audio["source_in"]) == (0, 4 * SEC, 0)
    assert audio["params"] == {"volume_db": -6, "eq_low_db": 3, "fade_in": SEC}
    assert video["params"] == {"fade_in": SEC, "opacity": 0.5, "mute_audio": True}
    assert "volume_db" in audio["automation"] and "automation" not in video
    assert video["link"] == audio["link"]
    with pytest.raises(TimelineError):
        ed.do(op="clip.detach_audio", clip_ids=[a])  # ya está separado


@pytest.mark.parametrize("media", ["mute", "i1"])
def test_detach_needs_a_video_with_sound(media):
    ed = Ed()
    cid = ed.do(op="clip.add", media_id=media, start=0, duration=SEC).info["clip_id"]
    with pytest.raises(TimelineError):
        ed.do(op="clip.detach_audio", clip_ids=[cid])


def test_linked_clips_move_trim_split_and_delete_together():
    ed = Ed()
    a, audio_id = _detached(ed)
    ed.do(op="clip.move", items=[{"clip_id": a, "start": 10 * SEC}])
    assert ed.clip(audio_id)["timeline_start"] == 10 * SEC
    ed.do(op="clip.trim", clip_id=audio_id, edge="end", time=13 * SEC)
    assert ed.clip(a)["duration"] == 3 * SEC
    ed.do(op="clip.trim", clip_id=a, edge="start", time=11 * SEC)
    assert ed.clip(audio_id)["source_in"] == SEC and ed.clip(audio_id)["timeline_start"] == 11 * SEC
    right = ed.do(op="clip.split", time=12 * SEC, clip_ids=[a]).info["clip_ids"]
    assert len(right) == 2  # también se divide el audio
    v_right, a_right = (ed.clip(c) for c in right)
    assert v_right["link"] == a_right["link"] != ed.clip(a)["link"]  # dos pares, dos vínculos
    assert ed.clip(a)["link"] == ed.clip(audio_id)["link"]
    ed.do(op="clip.delete", clip_ids=[right[0]])
    assert all(c["id"] not in right for t in ed.doc["timeline"]["tracks"] for c in t["clips"])


def test_ignore_link_edits_a_single_clip_and_a_lonely_clip_loses_its_link():
    ed = Ed()
    a, audio_id = _detached(ed)
    ed.do(op="clip.move", items=[{"clip_id": audio_id, "start": SEC}], ignore_link=True)
    assert ed.clip(a)["timeline_start"] == 0 and ed.clip(audio_id)["timeline_start"] == SEC
    ed.do(op="clip.delete", clip_ids=[a], ignore_link=True)
    assert "link" not in ed.clip(audio_id)


def test_link_and_unlink_rules():
    ed = Ed()
    a, b = _two_clips(ed)
    m = ed.do(op="clip.add", media_id="a1", start=SEC, duration=2 * SEC).info["clip_id"]
    with pytest.raises(TimelineError):
        ed.do(op="clip.link", clip_ids=[a, b])  # misma pista
    with pytest.raises(TimelineError):
        ed.do(op="clip.link", clip_ids=[b, m])  # no coinciden en el tiempo
    ed.do(op="clip.link", clip_ids=[a, m])
    assert ed.clip(a)["link"] == ed.clip(m)["link"]
    ed.do(op="clip.unlink", clip_ids=[m])
    assert "link" not in ed.clip(a) and "link" not in ed.clip(m)
    with pytest.raises(TimelineError):
        ed.do(op="clip.unlink", clip_ids=[m])


@pytest.mark.parametrize(
    "edit",
    [
        {"op": "clip.speed", "speed": 2},
        {"op": "clip.freeze", "time": SEC},
        {"op": "clip.speed_ramp", "points": [{"t": 0, "speed": 1}, {"t": 1, "speed": 2}]},
    ],
)
def test_speed_changes_refuse_linked_clips(edit):
    ed = Ed()
    a, _ = _detached(ed)
    with pytest.raises(TimelineError) as exc:
        ed.do(clip_id=a, **edit)
    assert exc.value.code == "timeline.linked"


def test_a_clip_cannot_jump_between_image_and_sound_tracks():
    ed = Ed()
    a, audio_id = _detached(ed)
    with pytest.raises(TimelineError):
        ed.do(op="clip.move", items=[{"clip_id": a, "start": 0, "track_id": ed.track("audio")["id"]}], ignore_link=True)
    with pytest.raises(TimelineError):
        ed.do(op="clip.update", clip_id=audio_id, params={"rotation": 10})  # el audio no tiene imagen


# ---- Pegar ----------------------------------------------------------------------------------------------------------


def _copied(ed, ids):
    return [
        {"track_id": t["id"], "clip": copy.deepcopy(c)}
        for t in ed.doc["timeline"]["tracks"]
        for c in t["clips"]
        if c["id"] in ids
    ]


def test_paste_keeps_distances_tracks_and_links_with_new_ids():
    ed = Ed()
    a, audio_id = _detached(ed)
    items = _copied(ed, {a, audio_id})
    new = ed.do(op="clip.paste", items=items, time=20 * SEC).info["clip_ids"]
    v, s = (ed.clip(c) for c in new)
    assert {v["timeline_start"], s["timeline_start"]} == {20 * SEC}
    assert v in ed.track("video")["clips"] and s in ed.track("audio")["clips"]
    assert v["link"] == s["link"] != ed.clip(a)["link"]
    assert set(new).isdisjoint({a, audio_id})


def test_paste_modes():
    ed = Ed()
    a, b = _two_clips(ed)
    items = _copied(ed, {a})
    with pytest.raises(TimelineError) as exc:
        ed.do(op="clip.paste", items=items, time=2 * SEC)
    assert "pegar insertando" in exc.value.user_message
    ed.do(op="clip.paste", items=items, time=6 * SEC, mode="overwrite")
    assert ed.spans(ed.track("video")) == [(0, 120), (120, 180), (180, 300)]
    ed.undo()
    ed.do(op="clip.paste", items=items, time=4 * SEC, mode="insert")
    assert ed.spans(ed.track("video")) == [(0, 120), (120, 240), (240, 360)]


def test_paste_rejects_clips_of_media_that_is_not_in_the_project():
    ed = Ed()
    a, _ = _two_clips(ed)
    items = _copied(ed, {a})
    items[0]["clip"]["media_id"] = "otro"
    with pytest.raises(TimelineError):
        ed.do(op="clip.paste", items=items, time=10 * SEC)


def test_paste_attributes_by_group():
    ed = Ed()
    a, b = _two_clips(ed)
    ed.do(op="clip.update", clip_id=a, params={"rotation": 30, "flip_h": True, "opacity": 0.5, "volume_db": -10})
    ed.do(op="clip.automation.set", clip_id=a, param="rotation",
          points=[{"t": 0, "v": 0}, {"t": 3 * SEC, "v": 30}])  # fmt: skip
    ed.do(op="clip.update", clip_id=b, params={"x": 0.2})
    r = ed.do(op="clip.paste_attributes", clip_ids=[b], source_clip_id=a, groups=["transform"])
    assert r.label == "Pegar atributos (transformación)"
    params = ed.clip(b)["params"]
    assert params == {"rotation": 30, "flip_h": True}  # «x» no estaba en el origen: queda igual que él (sin valor)
    assert ed.clip(b)["automation"]["rotation"][-1]["t"] == 3 * SEC
    ed.do(op="clip.paste_attributes", clip_ids=[b], source_clip_id=a, groups=["opacity", "audio"])
    assert ed.clip(b)["params"]["opacity"] == 0.5 and ed.clip(b)["params"]["volume_db"] == -10


def test_pasting_audio_attributes_never_unmutes_a_detached_video():
    # Encontrado al probarlo en la interfaz: pegar los atributos de una imagen quitaba el silencio del vídeo con el
    # audio separado, que volvía a sonar (sonido doble).
    ed = Ed()
    a, _ = _detached(ed)
    img = ed.do(op="clip.add", media_id="i1", start=20 * SEC, duration=SEC).info["clip_id"]
    ed.do(op="clip.update", clip_id=img, params={"rotation": 10})
    ed.do(op="clip.paste_attributes", clip_ids=[a], source_clip_id=img, groups=["audio", "transform"])
    assert ed.clip(a)["params"]["mute_audio"] is True and ed.clip(a)["params"]["rotation"] == 10


def test_pasting_image_attributes_on_a_sound_clip_skips_them():
    ed = Ed()
    a, audio_id = _detached(ed)
    ed.do(op="clip.update", clip_id=a, params={"rotation": 30})
    ed.do(op="clip.update", clip_id=audio_id, params={"volume_db": -2})
    ed.do(op="clip.paste_attributes", clip_ids=[audio_id], source={"params": {"rotation": 30, "volume_db": -9}})
    assert ed.clip(audio_id)["params"].get("rotation") is None and ed.clip(audio_id)["params"]["volume_db"] == -9


# ---- Propiedad: cualquier secuencia válida se deshace por completo --------------------------------------------------


@pytest.mark.parametrize("seed", range(30))
def test_random_sequences_of_new_operations_undo_to_the_start(seed):
    rnd = random.Random(seed)
    ed = Ed()
    start = copy.deepcopy(ed.doc)
    applied = 0
    for _ in range(25):
        clips = [(t, c) for t in ed.doc["timeline"]["tracks"] for c in t["clips"]]
        pick = rnd.choice(clips)[1]["id"] if clips else None
        t = rnd.randrange(0, 30) * 10 * FRAME
        options = [
            {"op": "clip.add", "media_id": rnd.choice(["v1", "v2", "a1", "i1"]), "start": t,
             "duration": rnd.randrange(1, 4) * SEC, "mode": rnd.choice(["normal", "insert", "overwrite"]),
             "all_tracks": rnd.random() < 0.3},
        ]  # fmt: skip
        if pick:
            options += [
                {"op": "clip.detach_audio", "clip_ids": [pick]},
                {"op": "clip.move", "items": [{"clip_id": pick, "start": t}]},
                {"op": "clip.split", "time": t, "clip_ids": [pick]},
                {"op": "clip.delete", "clip_ids": [pick], "ripple": rnd.random() < 0.5},
                {"op": "clip.trim", "clip_id": pick, "edge": rnd.choice(["start", "end"]), "time": t},
                {"op": "clip.unlink", "clip_ids": [pick]},
                {"op": "clip.update", "clip_id": pick, "params": {"rotation": rnd.choice([0, 15, 90])}},
                {"op": "clip.paste", "items": _copied(ed, {pick}), "time": t,
                 "mode": rnd.choice(["normal", "insert", "overwrite"])},
            ]  # fmt: skip
            if len(clips) > 1:
                other = rnd.choice(clips)[1]["id"]
                options.append({"op": "clip.link", "clip_ids": [pick, other]})
                options.append({"op": "clip.paste_attributes", "clip_ids": [pick], "source_clip_id": other})
        try:
            ed.do(**rnd.choice(options))
            applied += 1
        except TimelineError:
            pass  # una operación no válida se rechaza sin cambiar nada
        for track in ed.doc["timeline"]["tracks"]:  # los vínculos siempre agrupan clips que coinciden en el tiempo
            for c in track["clips"]:
                if c.get("link"):
                    partners = [p for tr in ed.doc["timeline"]["tracks"] for p in tr["clips"]
                                if p.get("link") == c["link"] and p is not c]  # fmt: skip
                    assert partners
    while ed.history:
        ed.undo()
    assert ed.doc == start and applied > 5


# ---- Exportación real del audio separado ----------------------------------------------------------------------------


@pytest.mark.integration
def test_detached_audio_exports_once_and_in_sync(media_files, tmp_path):
    from timeline_helpers import beep_times, edit, flash_times, make_doc, rms_db

    from vedit_engine.render import ExportSettings, build_plan, run_export

    st = ExportSettings(320, 240, None, "libx264", "low", "contain")
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, info = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=4 * SEC)
    original = run_export(build_plan(doc, st), tmp_path / "o", tmp_path / "t", "orig")["path"]
    doc, det = edit(doc, op="clip.detach_audio", clip_ids=[info["clip_id"]])
    doc, _ = edit(doc, op="clip.move", items=[{"clip_id": info["clip_id"], "start": SEC}])  # el audio va con él
    report = run_export(build_plan(doc, st), tmp_path / "d", tmp_path / "t", "detached")
    assert report["ok"], report["problems"]
    out = report["path"]
    flashes, beeps = flash_times(out, 30.0), beep_times(out)
    assert flashes and len(flashes) == len(beeps)
    assert all(abs(f - b) <= 1 / 30 for f, b in zip(flashes, beeps, strict=True))
    assert flashes[0] == pytest.approx(1.0, abs=1 / 30)
    assert rms_db(out) == pytest.approx(rms_db(original), abs=1.0)  # suena una vez (no el doble)
    # Moviendo solo el audio, el desfase es justo el pedido.
    doc, _ = edit(doc, op="clip.move", items=[{"clip_id": det["clip_ids"][0], "start": SEC + SEC // 2}], ignore_link=True)
    out2 = run_export(build_plan(doc, st), tmp_path / "s", tmp_path / "t", "shifted")["path"]
    pairs = list(zip(flash_times(out2, 30.0), beep_times(out2), strict=False))
    assert len(pairs) >= 3 and all(abs((b - f) - 0.5) <= 1 / 30 for f, b in pairs)


# ---- Migración de proyectos v1 → v2 con copia previa ----------------------------------------------------------------


def _as_v1(path):
    conn = sqlite3.connect(path)
    doc = json.loads(conn.execute("SELECT json FROM document").fetchone()[0])
    doc["schema_version"] = 1
    conn.execute("UPDATE document SET json=?", (json.dumps(doc),))
    conn.commit()
    conn.close()


def test_a_v1_project_is_migrated_and_the_original_is_kept(tmp_path):
    p = Project.create(tmp_path, "Viejo")
    p.close()
    _as_v1(p.path)
    backups = tmp_path / "backups"
    opened = Project.open(p.path, backups)
    assert opened.document["schema_version"] == migrations.CURRENT_VERSION == 4
    opened.close()
    copies = list((backups / p.path.stem / "migraciones").glob("*.vedit"))
    assert len(copies) == 1 and "antes-de-migrar-v1" in copies[0].name
    conn = sqlite3.connect(copies[0])
    assert json.loads(conn.execute("SELECT json FROM document").fetchone()[0])["schema_version"] == 1
    conn.close()
    for _ in range(12):  # muchas aperturas (copias rotativas) no borran la copia previa a la migración
        Project.open(p.path, backups).close()
    assert list((backups / p.path.stem / "migraciones").glob("*.vedit")) == copies


def test_without_a_backups_folder_the_copy_goes_next_to_the_project(tmp_path):
    p = Project.create(tmp_path, "Otro")
    p.close()
    _as_v1(p.path)
    Project.open(p.path).close()
    assert len(list(p.path.parent.glob(f"{p.path.stem}.antes-de-migrar-v1.*.vedit"))) == 1


# ---- El audio separado sigue a su video al cerrar o abrir huecos (informe del usuario, 2026-11-04) ----------------


def _three_with_detached_third(ed):
    """Tres clips seguidos en Video 1 y el audio del tercero separado en una pista de audio (vinculado)."""
    ids = [ed.do(op="clip.add", media_id="v1", start=i * 4 * SEC, duration=4 * SEC).info["clip_id"] for i in range(3)]
    audio_id = ed.do(op="clip.detach_audio", clip_ids=[ids[2]]).info["clip_ids"][0]
    return ids, audio_id


def _aligned(ed, video_id, audio_id):
    v, a = ed.clip(video_id), ed.clip(audio_id)
    return (v["timeline_start"], v["duration"]) == (a["timeline_start"], a["duration"])


def test_removing_an_earlier_clip_and_closing_the_gap_moves_the_detached_audio_too():
    ed = Ed()
    ids, audio_id = _three_with_detached_third(ed)
    ed.do(op="clip.delete", clip_ids=[ids[1]], ripple=True)
    assert ed.clip(ids[2])["timeline_start"] == 4 * SEC and _aligned(ed, ids[2], audio_id)
    ed.do(op="clip.delete", clip_ids=[ids[0]], ripple=True)
    assert ed.clip(ids[2])["timeline_start"] == 0 and _aligned(ed, ids[2], audio_id)
    # Sin cerrar el hueco nada se mueve.
    ed2 = Ed()
    ids2, audio2 = _three_with_detached_third(ed2)
    ed2.do(op="clip.delete", clip_ids=[ids2[0]])
    assert ed2.clip(ids2[2])["timeline_start"] == 8 * SEC and _aligned(ed2, ids2[2], audio2)


def test_freezing_and_speeding_up_earlier_clips_keep_the_detached_audio_in_place_with_its_video():
    ed = Ed()
    ids, audio_id = _three_with_detached_third(ed)
    ed.do(op="clip.freeze", clip_id=ids[0], time=SEC, duration=2 * SEC)  # empuja lo que sigue 2 s
    assert _aligned(ed, ids[2], audio_id) and ed.clip(ids[2])["timeline_start"] == 10 * SEC
    ed.do(op="clip.speed", clip_id=ids[1], speed=2, ripple=True)  # el segundo pasa a 2 s: lo siguiente vuelve 2 s
    assert _aligned(ed, ids[2], audio_id) and ed.clip(ids[2])["timeline_start"] == 8 * SEC


def test_when_the_detached_audio_would_collide_the_edit_is_refused_and_explained():
    ed = Ed()
    ids, audio_id = _three_with_detached_third(ed)
    music = ed.track("audio")
    ed.do(op="clip.add", media_id="a1", start=4 * SEC, duration=4 * SEC, track_id=music["id"])  # ocupa 4–8 s
    with pytest.raises(TimelineError) as exc:
        ed.do(op="clip.delete", clip_ids=[ids[1]], ripple=True)
    assert exc.value.code.endswith("linked_overlap") and "chocaría" in exc.value.user_message
    assert _aligned(ed, ids[2], audio_id)  # nada cambió
