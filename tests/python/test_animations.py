"""Animaciones de entrada, salida y bucle (ADR-0018): presets, keyframes generados, operación deshacible, cómo siguen al
clip al recortar, dividir y cortar, y exportación real con FFmpeg."""

import copy
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC, edit, make_doc

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.jsonpatch import apply_patch
from vedit_engine import animations as an
from vedit_engine import automation as au
from vedit_engine.media import ffmpeg
from vedit_engine.render.chapters import chapter_bar_scene, chapters_from_markers
from vedit_engine.render.snapshot import save_frame
from vedit_engine.timeline import TimelineError, apply_edit

ROOT = Path(__file__).resolve().parents[2]
PRESETS = {p["id"]: p for p in an.load_presets(ROOT / "config" / "animations" / "presets")}
IN, OUT, LOOP = PRESETS["aparecer-deslizando"], PRESETS["desvanecer-flotando"], PRESETS["latido"]


def _doc() -> dict:
    probe = {"container": "mov,mp4", "duration": 20 * SEC, "audio": None,
             "video": {"codec": "h264", "width": 320, "height": 240, "fps": {"num": 30, "den": 1}, "rotation": 0}}  # fmt: skip
    media = {"id": "v1", "path": "x.mp4", "kind": "video", "fingerprint": "f", "origin": "user", "duration": 20 * SEC,
             "probe": probe}  # fmt: skip
    return {
        "schema_version": 4, "id": "p", "name": "T", "created_at": "2026-11-29T00:00:00+00:00",
        "settings": {"width": 320, "height": 240, "fps": {"num": 30, "den": 1}, "sample_rate": 48000},
        "media": [media], "timeline": {"tracks": []}, "captions": [],
    }  # fmt: skip


class Ed:
    def __init__(self):
        self.doc = _doc()
        self.history = []

    def do(self, **e):
        r = apply_edit(self.doc, e)
        self.doc, inv = apply_patch(self.doc, r.patch)
        self.history.append(inv)
        return r

    def undo(self):
        self.doc, _ = apply_patch(self.doc, self.history.pop())

    @property
    def clips(self):
        return sorted((c for t in self.doc["timeline"]["tracks"] for c in t["clips"]), key=lambda c: c["timeline_start"])


def _clip(seconds=4):
    ed = Ed()
    cid = ed.do(op="clip.add", media_id="v1", start=0, duration=seconds * SEC).info["clip_id"]
    return ed, cid


def _value(clip, param, t):
    return au.value_at(clip["automation"][param], t)


# ---- Presets ---------------------------------------------------------------------------------------------------------


def test_the_example_presets_are_valid_and_sorted_by_kind():
    kinds = [p["kind"] for p in PRESETS.values()]
    assert kinds == sorted(kinds, key=["in", "out", "loop"].index)  # entradas, salidas y bucles, por ese orden
    assert {"aparecer-deslizando", "desvanecer-flotando", "latido"} <= set(PRESETS)
    for p in PRESETS.values():
        an.check_preset(p)


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p["tracks"]["opacity"].__setitem__(-1, {"u": 1, "v": 0.5}),  # una entrada que no acaba en neutro
        lambda p: p["tracks"]["x"].__setitem__(0, {"u": 0.2, "v": -0.1}),  # no empieza en u = 0
        lambda p: p["tracks"]["opacity"].__setitem__(0, {"u": 0, "v": 1.5}),  # opacidad fuera de 0–1
        lambda p: p["tracks"].__setitem__("zoom", [{"u": 0, "v": 0.5}, {"u": 1, "v": 1}]),  # zoom < 1: no se puede
        lambda p: p["tracks"].__setitem__("scale", [{"u": 0, "v": 1}, {"u": 1, "v": 1}]),  # parámetro no animable
        lambda p: p.__setitem__("kind", "loop"),  # un bucle debe empezar en neutro
        lambda p: p.__setitem__("id", "Con Espacios"),
    ],
)
def test_invalid_presets_are_rejected(change):
    bad = copy.deepcopy(IN)
    change(bad)
    with pytest.raises(an.AnimationError):
        an.check_preset(bad)


def test_a_broken_preset_file_is_skipped(tmp_path):
    (tmp_path / "bueno.json").write_text(json.dumps(IN), encoding="utf-8")
    (tmp_path / "roto.json").write_text("{no es json", encoding="utf-8")
    (tmp_path / "malo.json").write_text(json.dumps({**IN, "id": "malo", "kind": "out"}), encoding="utf-8")
    assert [p["id"] for p in an.load_presets(tmp_path)] == ["aparecer-deslizando"]


# ---- Keyframes generados -------------------------------------------------------------------------------------------


def test_in_out_and_loop_become_keyframes_with_the_right_values():
    ed, cid = _clip(4)
    ed.do(op="clip.animate", clip_ids=[cid], slot="in", preset=IN)
    ed.do(op="clip.animate", clip_ids=[cid], slot="out", preset=OUT)
    ed.do(op="clip.animate", clip_ids=[cid], slot="loop", preset=LOOP)
    c = ed.clips[0]
    half = SEC // 2
    assert _value(c, "opacity", 0) == 0 and _value(c, "x", 0) == pytest.approx(-0.15)
    assert _value(c, "opacity", half) == 1 and _value(c, "x", half) == 0  # la entrada acaba en el valor del clip
    assert _value(c, "opacity", 4 * SEC - half) == 1 and _value(c, "opacity", 4 * SEC) == 0
    assert _value(c, "y", 4 * SEC) == pytest.approx(-0.1)
    # Bucle entre 0,5 s y 3,5 s: 3 s / 0,8 s ≈ 4 ciclos de 0,75 s, cada uno sube a 1,08 a la mitad y vuelve a 1
    zoom = c["automation"]["zoom"]
    assert len(zoom) == 1 + 4 * 2 and zoom[0]["t"] == half and zoom[-1]["t"] == 4 * SEC - half
    peaks = [p for p in zoom if p["v"] > 1]
    assert [p["t"] for p in peaks] == [half + (3 * SEC) * (2 * k + 1) // 8 for k in range(4)]
    assert all(p["v"] == pytest.approx(1.08) for p in peaks)
    au.validate(c["automation"], c["duration"])


def test_values_are_relative_to_the_clip():
    """x se suma a la posición del clip y la opacidad se multiplica por la suya."""
    ed, cid = _clip(4)
    ed.do(op="clip.update", clip_ids=[cid], params={"x": 0.3, "opacity": 0.5})
    ed.do(op="clip.animate", clip_ids=[cid], slot="in", preset=IN)
    c = ed.clips[0]
    assert _value(c, "x", 0) == pytest.approx(0.15) and _value(c, "x", SEC) == pytest.approx(0.3)
    assert _value(c, "opacity", 0) == 0 and _value(c, "opacity", SEC) == pytest.approx(0.5)


def test_in_and_out_shrink_to_fit_a_short_clip():
    ed, cid = _clip(1)
    ed.do(op="clip.animate", clip_ids=[cid], slot="in", preset=IN, duration=2 * SEC)
    ed.do(op="clip.animate", clip_ids=[cid], slot="out", preset=OUT, duration=2 * SEC)
    c = ed.clips[0]
    assert an.windows(c["animations"], c["duration"]) == {"in": (0, SEC // 2), "out": (SEC // 2, SEC)}
    assert _value(c, "opacity", SEC // 2) == 1  # se tocan en el valor del clip


def test_the_users_own_keyframes_outside_the_animation_are_kept_and_come_back():
    ed, cid = _clip(4)
    own = [{"t": 0, "v": 0.0, "ease": "linear"}, {"t": 2 * SEC, "v": 0.2, "ease": "linear"}, {"t": 4 * SEC, "v": 0.0, "ease": "linear"}]
    ed.do(op="clip.automation.set", clip_id=cid, param="x", points=copy.deepcopy(own))
    ed.do(op="clip.animate", clip_ids=[cid], slot="in", preset=IN)
    c = ed.clips[0]
    assert {"t": 2 * SEC, "v": 0.2, "ease": "linear"} in c["automation"]["x"]
    assert _value(c, "x", 0) == pytest.approx(-0.15)  # 0 (keyframe propio) − 0,15
    assert c["animations"]["base"]["x"] == own
    ed.do(op="clip.animate", clip_ids=[cid], slot="in", preset=None)
    c = ed.clips[0]
    assert c["automation"] == {"x": own} and "animations" not in c


def test_keyframes_of_an_animated_parameter_cannot_be_edited_by_hand():
    ed, cid = _clip(4)
    ed.do(op="clip.animate", clip_ids=[cid], slot="loop", preset=LOOP)
    with pytest.raises(TimelineError) as err:
        ed.do(op="clip.automation.point", clip_id=cid, param="zoom", t=SEC, v=2)
    assert err.value.code == "timeline.animated_param" and "Latido" in err.value.user_message
    ed.do(op="clip.automation.point", clip_id=cid, param="x", t=SEC, v=0.1)  # otro parámetro, sí


def test_apply_and_remove_undo_exactly():
    ed, cid = _clip(4)
    before = copy.deepcopy(ed.doc)
    ed.do(op="clip.animate", clip_ids=[cid], slot="in", preset=IN)
    ed.do(op="clip.animate", clip_ids=[cid], slot="loop", preset=LOOP, duration=SEC)
    ed.do(op="clip.animate", clip_ids=[cid], slot="in", preset=None)
    assert set(ed.clips[0]["animations"]) == {"loop"} and set(ed.clips[0]["automation"]) == {"zoom"}
    for _ in range(3):
        ed.undo()
    assert ed.doc == before


@pytest.mark.parametrize(
    "args, code",
    [
        ({"slot": "in", "preset": OUT}, "timeline.bad_animation"),  # preset de salida en la entrada
        ({"slot": "middle", "preset": IN}, "timeline.bad_argument"),
        ({"slot": "in", "preset": IN, "duration": SEC // 100}, "timeline.bad_animation"),
        ({"slot": "in", "preset": {**IN, "tracks": {}}}, "timeline.bad_animation"),
        ({"slot": "in", "preset": None}, "timeline.no_change"),  # quitar lo que no hay
    ],
)
def test_bad_requests_are_rejected(args, code):
    ed, cid = _clip(4)
    with pytest.raises(TimelineError) as err:
        ed.do(op="clip.animate", clip_ids=[cid], **args)
    assert err.value.code == code


def test_audio_and_graphics_clips_are_not_animated():
    ed, cid = _clip(4)
    ed.do(op="track.add", kind="audio")
    audio = next(t for t in ed.doc["timeline"]["tracks"] if t["kind"] == "audio")
    sound = ed.do(op="clip.add", media_id="v1", start=0, duration=SEC, track_id=audio["id"]).info["clip_id"]
    with pytest.raises(TimelineError) as err:
        ed.do(op="clip.animate", clip_ids=[sound], slot="in", preset=IN)
    assert "audio" in err.value.user_message
    scene = chapter_bar_scene(chapters_from_markers([], SEC), SEC)
    title = ed.do(op="graphic.add", scene=scene, start=0, duration=SEC).info["clip_id"]
    with pytest.raises(TimelineError) as err:
        ed.do(op="clip.animate", clip_ids=[title], slot="in", preset=IN)
    assert "títulos y gráficos" in err.value.user_message


# ---- Siguen al clip ------------------------------------------------------------------------------------------------


def test_trimming_keeps_the_in_at_the_start_and_the_out_at_the_end():
    ed, cid = _clip(4)
    ed.do(op="clip.animate", clip_ids=[cid], slot="in", preset=IN)
    ed.do(op="clip.animate", clip_ids=[cid], slot="out", preset=OUT)
    ed.do(op="clip.trim", clip_id=cid, edge="end", time=3 * SEC)
    c = ed.clips[0]
    assert _value(c, "opacity", 3 * SEC) == 0 and _value(c, "opacity", 3 * SEC - SEC // 2) == 1
    ed.do(op="clip.trim", clip_id=cid, edge="start", time=SEC)
    c = ed.clips[0]
    assert c["duration"] == 2 * SEC and _value(c, "opacity", 0) == 0 and _value(c, "x", 0) == pytest.approx(-0.15)
    assert _value(c, "opacity", 2 * SEC) == 0
    ed.do(op="clip.trim", clip_id=cid, edge="end", time=6 * SEC)  # alargar: la salida va al nuevo final
    c = ed.clips[0]
    assert _value(c, "opacity", 5 * SEC - SEC // 2) == 1 and _value(c, "opacity", 5 * SEC) == 0


def test_trimming_the_start_shifts_the_users_own_keyframes_too():
    ed, cid = _clip(4)
    ed.do(op="clip.automation.set", clip_id=cid, param="x", points=[{"t": 0, "v": 0.0}, {"t": 3 * SEC, "v": 0.4}])
    ed.do(op="clip.animate", clip_ids=[cid], slot="in", preset=IN)
    ed.do(op="clip.trim", clip_id=cid, edge="start", time=SEC)
    c = ed.clips[0]
    assert 2 * SEC in [p["t"] for p in c["animations"]["base"]["x"]]  # el keyframe de los 3 s, ahora a los 2 s
    assert _value(c, "x", 2 * SEC) == pytest.approx(0.4) and _value(c, "x", SEC) == pytest.approx(0.4 * 2 / 3)


def test_split_leaves_the_in_on_the_left_and_the_out_on_the_right():
    ed, cid = _clip(4)
    for slot, preset in (("in", IN), ("out", OUT), ("loop", LOOP)):
        ed.do(op="clip.animate", clip_ids=[cid], slot=slot, preset=preset)
    before = copy.deepcopy(ed.doc)
    ed.do(op="clip.split", clip_id=cid, time=2 * SEC)
    left, right = ed.clips
    assert set(left["animations"]) == {"in", "loop"} and set(right["animations"]) == {"out", "loop"}
    assert _value(left, "opacity", 0) == 0 and _value(left, "opacity", 2 * SEC) == 1  # sin salida en la izquierda
    assert _value(right, "opacity", 0) == 1 and _value(right, "opacity", 2 * SEC) == 0
    assert "x" not in right["automation"] and "y" not in left["automation"]
    ed.undo()
    assert ed.doc == before


def test_removing_a_range_keeps_the_in_on_the_first_piece_and_the_out_on_the_last():
    ed, cid = _clip(6)
    ed.do(op="clip.animate", clip_ids=[cid], slot="in", preset=IN)
    ed.do(op="clip.animate", clip_ids=[cid], slot="out", preset=OUT)
    ed.do(op="timeline.remove_ranges", ranges=[{"start": 2 * SEC, "end": 3 * SEC}])
    first, last = ed.clips
    assert set(first["animations"]) == {"in"} and set(last["animations"]) == {"out"}
    assert _value(first, "opacity", first["duration"]) == 1 and _value(last, "opacity", 0) == 1


# ---- Servicio y exportación real -----------------------------------------------------------------------------------

TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}


def test_the_service_lists_presets_and_applies_one_by_id(tmp_path, media_files):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as client:
        listed = client.get("/api/animations/presets", headers=H).json()["presets"]
        assert {p["id"] for p in listed} >= set(PRESETS)
        client.post("/api/projects", json={"name": "Animaciones"}, headers=H)
        (m,) = client.post("/api/project/media/import", json={"paths": [str(media_files["frame.png"])]}, headers=H).json()["imported"]
        state = client.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0, "duration": 2 * SEC}, headers=H).json()
        cid = state["info"]["clip_id"]
        r = client.post("/api/project/edit", json={"op": "clip.animate", "clip_ids": [cid], "slot": "in", "preset": "latido"}, headers=H)
        assert r.status_code >= 400  # latido es un bucle
        r = client.post("/api/project/edit", json={"op": "clip.animate", "clip_ids": [cid], "slot": "in", "preset": "no-existe"}, headers=H)
        assert r.status_code >= 400 and "no existe" in r.text
        r = client.post("/api/project/edit", json={"op": "clip.animate", "clip_ids": [cid], "slot": "in", "preset": "aparecer-deslizando"}, headers=H)
        assert r.status_code == 200 and r.json()["label"] == "Animación de entrada «Aparecer deslizando»"


def _png(path) -> np.ndarray:
    raw = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, dtype=np.uint8).astype(np.float64).reshape(1080, 1920)


@pytest.mark.integration
def test_the_export_draws_the_animation(media_files, tmp_path):
    """Con FFmpeg real: la entrada empieza transparente y desplazada a la izquierda, a mitad va por el camino y al
    terminar el clip está entero en su sitio; el latido amplía la imagen; la salida acaba en negro."""
    doc, ids = make_doc(media_files, ["frame.png"])
    doc, info = edit(doc, op="clip.add", media_id=ids["frame.png"], start=0, duration=4 * SEC)
    cid = info["clip_id"]
    doc, _ = edit(doc, op="clip.animate", clip_ids=[cid], slot="in", preset=IN, duration=SEC)
    doc, _ = edit(doc, op="clip.animate", clip_ids=[cid], slot="out", preset=OUT, duration=SEC)
    doc, _ = edit(doc, op="clip.animate", clip_ids=[cid], slot="loop", preset=LOOP, duration=2 * SEC)
    ref, _ = edit(doc, op="clip.animate", clip_ids=[cid], slot="loop", preset=None)
    ref, _ = edit(ref, op="clip.animate", clip_ids=[cid], slot="in", preset=None)
    ref, _ = edit(ref, op="clip.animate", clip_ids=[cid], slot="out", preset=None)

    def frame(d, seconds, name):
        return _png(save_frame(d, round(seconds * 30) * SEC // 30, tmp_path / name, tmp_path / "t", name))

    still = frame(ref, 1.0, "quieto")
    lit = still.mean()
    start, mid, settled = frame(doc, 0.0, "inicio"), frame(doc, 0.5, "mitad"), frame(doc, 1.0, "entrada-fin")
    peak, end = frame(doc, 2.0, "latido"), frame(doc, 3.9, "salida")
    assert start.mean() < 0.05 * lit  # opacidad 0
    assert 0.3 * lit < mid.mean() < 0.95 * lit  # a medias
    assert np.abs(settled - still).mean() < 2  # al acabar la entrada, igual que sin animación
    # A mitad de la entrada (ease_out_cubic) x = −0,15 · (1 − 0,875) = −0,01875 del ancho: 36 px a la izquierda,
    # así que la última columna con imagen es la 1883 (sin animación, la 1919). Tolerancia de 10 px: con keyframes
    # normales de x (sin animaciones) la exportación ya se desvía hasta 8 px a 1080p (medido el 2026-11-29: lineal de
    # −0,15 a 0 en 1 s da la columna 1767 en vez de la 1775 en el fotograma 15).
    lit_cols = np.flatnonzero(mid.mean(axis=0) > 10)
    assert abs(int(lit_cols[-1]) - 1883) <= 10, lit_cols[-1]
    assert np.flatnonzero(still.mean(axis=0) > 10)[-1] == 1919
    # El latido (zoom 1,08 en su punto más alto, a los 2 s) amplía la imagen: ya no coincide con la quieta
    assert np.abs(peak - still).mean() > 5
    assert end.mean() < 0.25 * lit  # la salida casi ha terminado en transparente
