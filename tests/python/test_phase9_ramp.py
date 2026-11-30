"""Fase 9 · rampas de velocidad: matemática, operación (con keyframes, subtítulos y deshacer) y exportación real."""

from fractions import Fraction

import pytest
from test_phase7_feedback import caption_set
from timeline_helpers import SEC, beep_times, edit, flash_times, make_doc, stream_start

from vedit_core.errors import VeditError
from vedit_core.jsonpatch import apply_patch
from vedit_engine import speed_ramp
from vedit_engine.captions.project import project_cues
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import apply_edit, timeline_end, validate_semantics

FRAME = SEC // 30
POINTS = [{"at": 0, "speed": 1}, {"at": 1, "speed": 3}]


def pts(*pairs):
    return speed_ramp.validate_points([{"at": a, "speed": s} for a, s in pairs])


# ---- Matemática --------------------------------------------------------------------------------------------------------------


def test_speed_at_interpolates_and_is_constant_outside_the_points():
    p = pts((0.2, 1), (0.8, 3))
    assert speed_ramp.speed_at(p, 0.0) == 1 and speed_ramp.speed_at(p, 1.0) == 3
    assert speed_ramp.speed_at(p, 0.5) == pytest.approx(2.0)
    assert speed_ramp.speed_at(p, 0.5, "smooth") == pytest.approx(2.0)  # simétrico
    assert speed_ramp.speed_at(p, 0.35, "smooth") < speed_ramp.speed_at(p, 0.35, "linear")  # arranca más despacio


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [{"at": 0, "speed": 1}],
        [{"at": 0, "speed": 1}, {"at": 0, "speed": 2}],
        [{"at": -0.1, "speed": 1}, {"at": 1, "speed": 2}],
        [{"at": 0, "speed": 0.1}, {"at": 1, "speed": 2}],
        [{"at": 0, "speed": 1}, {"at": 1, "speed": 9}],
        [{"at": 0, "speed": "x"}, {"at": 1, "speed": 2}],
    ],
)
def test_invalid_points_are_refused(bad):
    with pytest.raises(VeditError):
        speed_ramp.validate_points(bad)


def test_layout_is_contiguous_in_the_source_and_matches_the_integral_of_the_speed():
    grid_floor = lambda x: x // FRAME * FRAME  # noqa: E731
    span = 8 * SEC
    speeds = speed_ramp.piece_speeds(pts((0, 1), (1, 3)), 16)
    plan = speed_ramp.layout(span, speeds, FRAME, grid_floor)
    assert plan is not None and len(plan) == 16
    assert plan[0][0] == 0 and all(a[0] < b[0] for a, b in zip(plan, plan[1:], strict=False))
    total = sum(d for _s, d, _v in plan)
    ideal = sum(Fraction(span, 16) / s for s in speeds)  # el material se reparte a partes iguales
    assert abs(total - float(ideal)) <= 16 * FRAME
    assert [s for _a, _d, s in plan] == sorted(s for _a, _d, s in plan)  # acelera siempre


def test_a_short_clip_gets_fewer_steps_instead_of_failing():
    floor = lambda x: x // FRAME * FRAME  # noqa: E731
    plan = speed_ramp.plan_ramp(SEC // 3, pts((0, 1), (1, 2)), 64, "linear", FRAME, floor)
    assert 2 <= len(plan) < 64 and all(d >= 2 * FRAME for _s, d, _v in plan)
    with pytest.raises(VeditError):
        speed_ramp.plan_ramp(FRAME * 2, pts((0, 1), (1, 2)), 8, "linear", FRAME, floor)


# ---- Operación ---------------------------------------------------------------------------------------------------------------


@pytest.fixture
def doc(media_files):
    d, ids = make_doc(media_files, ["sync.mp4"])
    d, info = edit(d, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=8 * SEC)
    d, _ = edit(
        d, op="clip.add", media_id=ids["sync.mp4"], start=8 * SEC, source_in=0, duration=2 * SEC
    )  # un clip detrás
    return d, info["clip_id"], ids["sync.mp4"]


def clips(d):
    return sorted((c for t in d["timeline"]["tracks"] for c in t["clips"]), key=lambda c: c["timeline_start"])


def test_a_ramp_replaces_the_clip_with_contiguous_pieces_and_ripples(doc):
    d, cid, _ = doc
    new, info = edit(d, op="clip.speed_ramp", clip_id=cid, points=POINTS, steps=12, ripple=True)
    pieces = [c for c in clips(new) if c.get("ramp")]
    assert len(pieces) == 12 == info["steps"] and pieces[0]["id"] == cid and info["clip_ids"][0] == cid
    assert {p["ramp"]["id"] for p in pieces} == {info["ramp_id"]}
    for a, b in zip(pieces, pieces[1:], strict=False):
        assert b["timeline_start"] == a["timeline_start"] + a["duration"]
        assert b["source_in"] == a["source_in"] + int(a["duration"] * Fraction(a["speed"]["num"], a["speed"]["den"]))
    speeds = [Fraction(p["speed"]["num"], p["speed"]["den"]) for p in pieces]
    assert speeds == sorted(speeds) and 1 <= speeds[0] < speeds[-1] <= 3
    assert pieces[-1]["source_in"] + int(pieces[-1]["duration"] * speeds[-1]) <= 8 * SEC
    assert abs(pieces[-1]["source_in"] + int(pieces[-1]["duration"] * speeds[-1]) - 8 * SEC) <= 2 * SEC // 30
    last = clips(new)[-1]
    assert (
        last["timeline_start"] == pieces[-1]["timeline_start"] + pieces[-1]["duration"]
    )  # el clip de detrás se desplazó
    validate_semantics(new)


def test_without_ripple_a_ramp_that_makes_the_clip_longer_collides(doc):
    d, cid, _ = doc
    slow = [{"at": 0, "speed": 1}, {"at": 1, "speed": 0.5}]
    with pytest.raises(VeditError) as exc:
        apply_edit(d, {"op": "clip.speed_ramp", "clip_id": cid, "points": slow})
    assert exc.value.code == "timeline.overlap"
    shorter, _ = edit(d, op="clip.speed_ramp", clip_id=cid, points=POINTS)  # más corto: deja un hueco, sin error
    assert timeline_end(shorter) == 10 * SEC


def test_clear_merges_back_and_redoing_replaces_the_ramp(doc):
    d, cid, _ = doc
    ramped, _ = edit(d, op="clip.speed_ramp", clip_id=cid, points=POINTS, ripple=True)
    again, info = edit(
        ramped, op="clip.speed_ramp", clip_id=cid, points=[{"at": 0, "speed": 2}, {"at": 1, "speed": 1}], ripple=True
    )
    assert len([c for c in clips(again) if c.get("ramp")]) == info["steps"]
    assert Fraction(next(c for c in clips(again) if c["id"] == cid)["speed"]["num"], 1) >= 1
    cleared, ci = edit(again, op="clip.speed_ramp_clear", clip_id=cid, ripple=True)
    merged = next(c for c in clips(cleared) if c["id"] == ci["clip_id"])
    assert not any(c.get("ramp") for c in clips(cleared)) and "ramp" not in merged
    assert (
        merged["source_in"] == 0
        and abs(merged["duration"] - 8 * SEC) <= 2 * FRAME
        and merged["speed"] == {"num": 1, "den": 1}
    )
    assert clips(cleared)[-1]["timeline_start"] == merged["duration"]
    half, _ = edit(again, op="clip.speed_ramp_clear", clip_id=cid, speed=2, ripple=True)
    assert abs(next(c for c in clips(half) if c["id"] == cid)["duration"] - 4 * SEC) <= 2 * FRAME


def test_ramp_pieces_cannot_get_a_constant_speed_and_a_plain_clip_cannot_be_cleared(doc):
    d, cid, _ = doc
    ramped, _ = edit(d, op="clip.speed_ramp", clip_id=cid, points=POINTS, ripple=True)
    with pytest.raises(VeditError) as exc:
        apply_edit(ramped, {"op": "clip.speed", "clip_id": cid, "speed": 2})
    assert exc.value.code == "timeline.ramp_member"
    with pytest.raises(VeditError):
        apply_edit(d, {"op": "clip.speed_ramp_clear", "clip_id": cid})
    moved = {**ramped}
    tracks = [
        {
            **t,
            "clips": [{**c, "timeline_start": c["timeline_start"] + SEC} if c["id"] == cid else c for c in t["clips"]],
        }
        for t in ramped["timeline"]["tracks"]
    ]
    moved["timeline"] = {**ramped["timeline"], "tracks": tracks}
    with pytest.raises(VeditError) as exc:
        apply_edit(moved, {"op": "clip.speed_ramp_clear", "clip_id": cid})
    assert exc.value.code == "timeline.ramp_broken"


def test_a_ramp_is_one_undoable_patch(doc):
    d, cid, _ = doc
    result = apply_edit(d, {"op": "clip.speed_ramp", "clip_id": cid, "points": POINTS, "ripple": True})
    new, inverse = apply_patch(d, result.patch)
    back, _ = apply_patch(new, inverse)
    assert back == d


def test_keyframes_follow_the_image_through_the_ramp(doc):
    d, cid, _ = doc
    d, _ = edit(d, op="clip.update", clip_id=cid, params={"opacity": 1})
    d2 = {**d}
    tracks = [
        {
            **t,
            "clips": [
                {
                    **c,
                    "automation": {"opacity": [{"t": 0, "v": 0.0}, {"t": 4 * SEC, "v": 1.0}, {"t": 8 * SEC, "v": 0.0}]},
                }
                if c["id"] == cid
                else c
                for c in t["clips"]
            ],
        }
        for t in d["timeline"]["tracks"]
    ]
    d2["timeline"] = {**d["timeline"], "tracks": tracks}
    new, _ = edit(d2, op="clip.speed_ramp", clip_id=cid, points=POINTS, steps=8, ripple=True)
    pieces = [c for c in clips(new) if c.get("ramp")]
    # El pico de opacidad está en el material 4 s: el punto del montaje donde se muestra ese material
    peak = None
    for p in pieces:
        for pt in (p.get("automation") or {}).get("opacity", []):
            if pt["v"] == 1.0:
                peak = p["timeline_start"] + pt["t"]
    assert peak is not None
    shown = None
    for p in pieces:  # tiempo del montaje donde suena el material 4 s
        sp = Fraction(p["speed"]["num"], p["speed"]["den"])
        if p["source_in"] <= 4 * SEC < p["source_in"] + int(p["duration"] * sp):
            shown = p["timeline_start"] + int(Fraction(4 * SEC - p["source_in"]) / sp)
    assert abs(peak - shown) <= 2 * FRAME


def test_subtitles_do_not_lose_words_at_the_boundaries_between_steps(doc):
    d, cid, mid = doc
    d, _ = edit(
        d,
        op="captions.set",
        set=caption_set(
            mid,
            [
                (0.2, "uno dos tres cuatro cinco seis siete ocho nueve diez"),
                (4.0, "once doce trece catorce quince dieciséis"),
            ],
        ),
    )
    before = project_cues(d)
    ramped, _ = edit(d, op="clip.speed_ramp", clip_id=cid, points=POINTS, steps=16, ripple=True)
    cues = [c for c in project_cues(ramped) if c["clip_id"] in {p["id"] for p in clips(ramped) if p.get("ramp")}]
    words_before = [w["text"] for c in before for w in c["words"] if c["clip_id"] == cid]
    words_after = [w["text"] for c in sorted(cues, key=lambda c: c["start"]) for w in c["words"]]
    assert words_after == words_before and sum(c["cut_words"] for c in cues) == 0


# ---- Exportación real: el material sigue sincronizado -------------------------------------------------------------------------


def test_exported_ramp_keeps_every_flash_and_beep_where_the_ramp_puts_them(media_files, tmp_path):
    d, ids = make_doc(media_files, ["sync.mp4"])
    d, info = edit(d, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=8 * SEC)
    d, _ = edit(d, op="clip.speed_ramp", clip_id=info["clip_id"], points=POINTS, steps=16, ripple=True)
    pieces = [c for c in clips(d) if c.get("ramp")]

    def timeline_of(source_s: float) -> float:
        for p in pieces:
            sp = Fraction(p["speed"]["num"], p["speed"]["den"])
            lo, hi = p["source_in"], p["source_in"] + int(p["duration"] * sp)
            if lo <= source_s * SEC < hi or p is pieces[-1]:
                return float(p["timeline_start"] + Fraction(source_s * SEC - lo) / sp) / SEC
        raise AssertionError

    st = ExportSettings(320, 240, None, "libx264", "low", "contain")
    report = run_export(build_plan(d, st), tmp_path / "x", tmp_path / "t", "ramp")
    assert report["ok"], report["problems"]
    out = report["path"]
    flashes, beeps = (
        flash_times(out, 30, stream_start(out, "video")),
        beep_times(out, stream_start(out, "audio"), min_gap=0.2),
    )
    expected = [timeline_of(s) for s in range(8)]
    assert len(flashes) >= 7 and len(beeps) >= 7, (flashes, beeps)
    for want, got in zip(expected, flashes, strict=False):
        assert abs(got - want) <= 2 / 30, (
            want,
            got,
        )  # el destello cae donde la rampa pone ese material (±2 fotogramas)
    for f, b in zip(flashes, beeps, strict=False):
        assert abs(f - b) <= 2 / 30, (f, b)  # y su pitido, a menos de 2 fotogramas
    assert abs(report["duration_s"] - timeline_end(d) / SEC) <= 0.06
    print("destellos esperados:", [round(x, 2) for x in expected], "medidos:", [round(x, 2) for x in flashes])
