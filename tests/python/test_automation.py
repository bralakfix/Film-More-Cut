"""Keyframes (Fase 5): interpolación, expresiones de FFmpeg equivalentes, operaciones deshacibles y su conservación al
dividir, recortar y cortar clips."""

import copy
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from timeline_helpers import SEC

from vedit_core import timebase as tb
from vedit_core.jsonpatch import apply_patch
from vedit_engine import automation as au
from vedit_engine.media import ffmpeg
from vedit_engine.timeline import TimelineError, apply_edit, validate_semantics

F = tb.FLICKS_PER_SECOND
ROOT = Path(__file__).resolve().parents[2]

CURVE = [
    {"t": 0, "v": 0.0, "ease": "linear"},
    {"t": 2 * SEC, "v": -12.0, "ease": "ease_in_out"},
    {"t": 3 * SEC, "v": -12.0, "ease": "hold"},
    {"t": 4 * SEC, "v": 6.0, "ease": "ease_out"},
    {"t": 6 * SEC, "v": 0.0, "ease": "ease_in"},
]


def test_interpolation_values_and_edges():
    assert au.value_at(CURVE, -5) == 0.0 and au.value_at(CURVE, 10 * SEC) == 0.0
    assert au.value_at(CURVE, SEC) == pytest.approx(-6.0)  # lineal: mitad del tramo
    assert au.value_at(CURVE, int(2.5 * SEC)) == pytest.approx(-12.0)  # tramo -12 → -12 (ease_in_out)
    assert au.value_at(CURVE, int(3.5 * SEC)) == pytest.approx(
        -12.0
    )  # hold: mantiene el valor hasta el siguiente punto
    assert au.value_at(CURVE, 4 * SEC) == pytest.approx(6.0)  # y salta al llegar a él
    assert au.value_at(CURVE, 5 * SEC) == pytest.approx(6 + (0 - 6) * 0.75)  # ease_out a la mitad: 1-(0.5)^2
    assert au.value_at(CURVE, int(5.5 * SEC)) == pytest.approx(6 + (0 - 6) * 0.9375)
    assert au.value_at([{"t": SEC, "v": 3.0}], 0) == 3.0 and au.value_at([{"t": SEC, "v": 3.0}], 5 * SEC) == 3.0
    assert au.ease(0.5, "ease_in_out") == pytest.approx(0.5) and au.ease(0.25, "hold") == 0


def test_shared_vectors_with_the_ui_port_match_this_implementation():
    """El mismo archivo lo lee la prueba de TypeScript: la vista previa y la exportación usan la misma curva."""
    cases = json.loads((ROOT / "tests" / "fixtures" / "automation_cases.json").read_text(encoding="utf-8"))
    for case in cases:
        for t, want in case["expected"]:
            assert au.value_at(case["points"], t) == pytest.approx(want, abs=1e-9), (case["name"], t)


def test_sampled_envelope_matches_value_at():
    env = au.sample(CURVE, 6 * SEC, 1000)
    assert len(env) == 6000
    for k in (0, 500, 1999, 2000, 2500, 3200, 3999, 4500, 5999):
        assert env[k] == pytest.approx(au.value_at(CURVE, k * F / 1000), abs=1e-9)


def test_ffmpeg_expression_equals_the_python_curve():
    """La expresión de FFmpeg (para posición/opacidad animadas) da lo mismo que la curva de Python."""
    expr = au.ffmpeg_expr(CURVE, "t").replace(",", "\\,")
    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-f", "lavfi", "-i", f"aevalsrc=exprs={expr}:s=100:d=7",
         "-f", "f32le", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    got = np.frombuffer(out, dtype="<f4")
    want = np.array([au.value_at(CURVE, k * F / 100) for k in range(len(got))])
    assert np.abs(got - want).max() < 1e-4
    # Con desplazamiento: «t» de la línea de tiempo en vez del clip (el clip empieza en 10 s)
    shifted = au.ffmpeg_expr(CURVE, "t", offset_flicks=10 * SEC).replace(",", "\\,")
    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-f", "lavfi", "-i", f"aevalsrc=exprs={shifted}:s=100:d=17",
         "-f", "f32le", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    got = np.frombuffer(out, dtype="<f4")
    want = np.array([au.value_at(CURVE, k * F / 100 - 10 * SEC) for k in range(len(got))])
    assert np.abs(got - want).max() < 1e-4


def test_slice_preserves_the_shape_of_the_curve():
    for start, end in ((0, 3 * SEC), (SEC, 5 * SEC), (int(2.5 * SEC), int(3.7 * SEC)), (2 * SEC, 4 * SEC)):
        sl = au.slice_points(CURVE, start, end)
        assert sl[0]["t"] == 0 and sl[-1]["t"] == end - start
        for k in range(0, end - start + 1, SEC // 8):
            assert au.value_at(sl, k) == pytest.approx(au.value_at(CURVE, start + k), abs=0.06), (
                start,
                end,
                k,
            )  # tramos con suavización cortados: <0,3 % del recorrido


# ---- Operaciones sobre el documento -----------------------------------------------------------------------


def make_doc():
    probe = {"kind": "video", "duration": 20 * SEC, "audio": {"codec": "aac", "channels": 2, "sample_rate": 48000},
             "video": {"codec": "h264", "width": 320, "height": 240, "fps": {"num": 30, "den": 1}, "rotation": 0}}  # fmt: skip
    media = {
        "id": "v1",
        "path": "x.mp4",
        "kind": "video",
        "fingerprint": "f",
        "origin": "user",
        "duration": 20 * SEC,
        "probe": probe,
    }
    return {
        "schema_version": 4, "id": "p", "name": "T", "created_at": "2026-10-21T00:00:00+00:00",
        "settings": {"width": 320, "height": 240, "fps": {"num": 30, "den": 1}, "sample_rate": 48000},
        "media": [media], "timeline": {"tracks": []}, "captions": [],
    }  # fmt: skip


class Ed:
    def __init__(self):
        self.doc = make_doc()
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
        return [c for t in self.doc["timeline"]["tracks"] for c in t["clips"]]


def clip_with_volume_curve():
    ed = Ed()
    cid = ed.do(op="clip.add", media_id="v1", start=0, duration=8 * SEC).info["clip_id"]
    ed.do(op="clip.automation.set", clip_id=cid, param="volume_db", points=copy.deepcopy(CURVE))
    return ed, cid


def test_automation_ops_add_replace_remove_and_undo():
    ed = Ed()
    cid = ed.do(op="clip.add", media_id="v1", start=0, duration=8 * SEC).info["clip_id"]
    before = copy.deepcopy(ed.doc)
    ed.do(op="clip.automation.point", clip_id=cid, param="opacity", t=SEC, v=0.2)
    ed.do(op="clip.automation.point", clip_id=cid, param="opacity", t=0, v=1.0, ease="ease_out")
    ed.do(op="clip.automation.point", clip_id=cid, param="opacity", t=SEC, v=0.5)  # sustituye el del segundo 1
    pts = ed.clips[0]["automation"]["opacity"]
    assert [(p["t"], p["v"], p["ease"]) for p in pts] == [(0, 1.0, "ease_out"), (SEC, 0.5, "linear")]
    ed.do(op="clip.automation.remove", clip_id=cid, param="opacity", t=0)
    assert [p["t"] for p in ed.clips[0]["automation"]["opacity"]] == [SEC]
    ed.do(op="clip.automation.remove", clip_id=cid, param="opacity", t=SEC)
    assert "automation" not in ed.clips[0]
    for _ in range(5):
        ed.undo()
    assert ed.doc == before


@pytest.mark.parametrize(
    "edit",
    [
        {"param": "scale", "points": [{"t": 0, "v": 1}]},  # la escala no se automatiza
        {"param": "volume_db", "points": [{"t": 0, "v": 99}]},
        {"param": "volume_db", "points": [{"t": 9 * SEC, "v": 0}]},  # fuera del clip
        {"param": "opacity", "points": [{"t": 0, "v": 2}]},
        {"param": "volume_db", "points": [{"t": 0, "v": 0, "ease": "rebote"}]},
        {"param": "volume_db", "points": "no"},
        {"param": "volume_db", "points": [{"t": 0}]},
        {"param": "nope", "points": []},
    ],
)
def test_invalid_automation_is_rejected(edit):
    ed = Ed()
    cid = ed.do(op="clip.add", media_id="v1", start=0, duration=8 * SEC).info["clip_id"]
    with pytest.raises(TimelineError):
        ed.do(op="clip.automation.set", clip_id=cid, **edit)


def test_semantic_validation_catches_bad_documents():
    ed, _ = clip_with_volume_curve()
    bad = copy.deepcopy(ed.doc)
    bad["timeline"]["tracks"][0]["clips"][0]["automation"]["volume_db"][1]["t"] = 0  # repetido
    with pytest.raises(TimelineError):
        validate_semantics(bad)
    validate_semantics(ed.doc)


def curve_at(clip, t):
    return au.value_at(clip["automation"]["volume_db"], t)


def test_split_keeps_the_curve_continuous_and_undoes():
    ed, cid = clip_with_volume_curve()
    whole = copy.deepcopy(ed.clips[0])
    before = copy.deepcopy(ed.doc)
    ed.do(op="clip.split", clip_id=cid, time=int(2.5 * SEC))
    left, right = sorted(ed.clips, key=lambda c: c["timeline_start"])
    for k in range(0, int(2.5 * SEC), SEC // 4):
        assert curve_at(left, k) == pytest.approx(au.value_at(whole["automation"]["volume_db"], k), abs=1e-6)
    for k in range(0, int(5.5 * SEC), SEC // 4):
        assert curve_at(right, k) == pytest.approx(
            au.value_at(whole["automation"]["volume_db"], int(2.5 * SEC) + k), abs=1e-6
        )
    validate_semantics(ed.doc)
    ed.undo()
    assert ed.doc == before


def test_trim_and_cut_keep_the_curve_aligned_with_the_content():
    ed, cid = clip_with_volume_curve()
    whole = copy.deepcopy(ed.clips[0])
    ed.do(op="clip.trim", clip_id=cid, edge="start", time=SEC)  # recorta 1 s del inicio
    c = ed.clips[0]
    for k in range(0, 7 * SEC, SEC // 4):
        assert curve_at(c, k) == pytest.approx(au.value_at(whole["automation"]["volume_db"], SEC + k), abs=1e-6)
    ed.do(op="clip.trim", clip_id=cid, edge="end", time=5 * SEC)  # recorta el final
    c = ed.clips[0]
    assert c["automation"]["volume_db"][-1]["t"] == 4 * SEC
    # Quitar un tramo del medio (ripple en todas las pistas): los keyframes del resto se desplazan con su audio
    ed2, cid2 = clip_with_volume_curve()
    ed2.do(op="timeline.remove_ranges", ranges=[{"start": SEC, "end": 3 * SEC}])
    first, second = sorted(ed2.clips, key=lambda c: c["timeline_start"])
    assert curve_at(second, 0) == pytest.approx(au.value_at(CURVE, 3 * SEC))
    assert curve_at(second, SEC) == pytest.approx(au.value_at(CURVE, 4 * SEC))
    assert curve_at(first, SEC) == pytest.approx(au.value_at(CURVE, SEC))
    validate_semantics(ed2.doc)
