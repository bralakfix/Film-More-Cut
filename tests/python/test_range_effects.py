"""Efectos por tramo (etapa 12 del plan A–H): color, volumen y velocidad solo durante un tramo de un clip. Una operación
deshacible que corta el clip en los bordes, marca las piezas para listar y quitar el efecto, y exportación REAL midiendo
el brillo, el volumen y la duración de cada tramo."""

from __future__ import annotations

import subprocess

import numpy as np
import pytest
from p6_helpers import ff, solid_video
from timeline_helpers import SEC, make_doc, region_mean, stream_info

from vedit_core.errors import VeditError
from vedit_core.jsonpatch import apply_patch
from vedit_core.schemas import validate
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import apply_edit
from vedit_engine.timeline.ops import range_effects_listing


def _edit(doc: dict, **e) -> tuple[dict, dict]:
    result = apply_edit(doc, e)
    new, _ = apply_patch(doc, result.patch)
    validate("project", new)
    return new, result.info


@pytest.fixture
def doc_clip(tmp_path):
    files = {"gray.mp4": solid_video(tmp_path / "gray.mp4", "gray", 320, 240, 6, audio=True)}
    doc, ids = make_doc(files, ["gray.mp4"])
    doc["settings"].update(width=320, height=240)
    doc, info = _edit(doc, op="clip.add", media_id=ids["gray.mp4"], start=0)
    clip_id = doc["timeline"]["tracks"][0]["clips"][0]["id"]
    return doc, clip_id


def _clips(doc):
    return sorted((c for t in doc["timeline"]["tracks"] for c in t["clips"]), key=lambda c: (c["timeline_start"]))


# ---- Motor --------------------------------------------------------------------------------------------------------------


def test_color_en_un_tramo_corta_en_los_bordes_y_solo_cambia_el_tramo(doc_clip):
    doc, cid = doc_clip
    doc, info = _edit(doc, op="clip.range_effect", clip_id=cid, start=2 * SEC, end=4 * SEC, kind="color", value={"exposure": 1.0})
    clips = _clips(doc)
    assert [(c["timeline_start"], c["duration"]) for c in clips] == [(0, 2 * SEC), (2 * SEC, 2 * SEC), (4 * SEC, 2 * SEC)]
    assert (clips[1]["params"]["color"]["exposure"]) == 1.0
    assert "color" not in (clips[0].get("params") or {}) and "color" not in (clips[2].get("params") or {})
    [effect] = range_effects_listing(doc)
    assert effect["id"] == info["effect_id"] and effect["kind"] == "color"
    assert (effect["start"], effect["end"]) == (2 * SEC, 4 * SEC)


def test_un_tramo_al_principio_del_clip_solo_corta_una_vez(doc_clip):
    doc, cid = doc_clip
    doc, _ = _edit(doc, op="clip.range_effect", clip_id=cid, start=0, end=SEC, kind="volume", value=-20)
    clips = _clips(doc)
    assert len(clips) == 2 and clips[0]["params"]["volume_db"] == -20.0 and "volume_db" not in (clips[1].get("params") or {})


def test_tres_efectos_de_tipo_distinto_conviven_y_se_quitan_por_separado(doc_clip):
    doc, cid = doc_clip
    doc, c = _edit(doc, op="clip.range_effect", clip_id=cid, start=1 * SEC, end=3 * SEC, kind="color", value={"saturation": -50})
    inner = next(x for x in _clips(doc) if x["timeline_start"] == 1 * SEC)
    doc, v = _edit(doc, op="clip.range_effect", clip_id=inner["id"], start=1 * SEC, end=3 * SEC, kind="volume", value=-12)
    doc, s = _edit(doc, op="clip.range_effect", clip_id=inner["id"], start=1 * SEC, end=3 * SEC, kind="speed", value=2)
    effects = {e["kind"]: e for e in range_effects_listing(doc)}
    assert set(effects) == {"color", "volume", "speed"}
    assert effects["speed"]["end"] - effects["speed"]["start"] == SEC  # 2 s de material a 2× = 1 s
    total = max(x["timeline_start"] + x["duration"] for x in _clips(doc))
    assert total == 5 * SEC  # los clips siguientes se desplazan (6 s - 1 s)
    # Quitar la velocidad restaura 1× y la duración; color y volumen siguen.
    doc, _ = _edit(doc, op="clip.range_effect_remove", effect_id=s["effect_id"])
    piece = next(x for x in _clips(doc) if x["timeline_start"] == 1 * SEC)
    assert piece["speed"] == {"num": 1, "den": 1} and piece["duration"] == 2 * SEC
    assert piece["params"]["color"]["saturation"] == -50 and piece["params"]["volume_db"] == -12.0
    doc, _ = _edit(doc, op="clip.range_effect_remove", effect_id=c["effect_id"])
    doc, _ = _edit(doc, op="clip.range_effect_remove", effect_id=v["effect_id"])
    piece = next(x for x in _clips(doc) if x["timeline_start"] == 1 * SEC)
    assert "color" not in piece["params"] and "volume_db" not in piece["params"] and "range_effects" not in piece
    assert range_effects_listing(doc) == []
    assert len(_clips(doc)) == 3  # los cortes se quedan (documentado)


def test_dos_efectos_del_mismo_tipo_en_el_mismo_tramo_se_rechazan(doc_clip):
    doc, cid = doc_clip
    doc, _ = _edit(doc, op="clip.range_effect", clip_id=cid, start=SEC, end=2 * SEC, kind="volume", value=-6)
    inner = next(x for x in _clips(doc) if x["timeline_start"] == SEC)
    with pytest.raises(VeditError) as exc:
        apply_edit(doc, {"op": "clip.range_effect", "clip_id": inner["id"], "start": SEC, "end": 2 * SEC, "kind": "volume", "value": -3})  # fmt: skip
    assert exc.value.code == "timeline.overlap_effect"


@pytest.mark.parametrize(
    "args, code",
    [
        ({"kind": "blur", "value": 1}, "timeline.bad_argument"),
        ({"kind": "volume", "value": 99}, "timeline.bad_argument"),
        ({"kind": "color", "value": {}}, "timeline.bad_argument"),
        ({"kind": "color", "value": {"exposure": "mucho"}}, "timeline.bad_argument"),
        ({"kind": "speed", "value": 10}, "timeline.bad_speed"),
        ({"kind": "volume", "value": -6, "start": 7 * SEC, "end": 8 * SEC}, "timeline.bad_range"),
    ],
)  # fmt: skip
def test_argumentos_no_validos_no_cambian_nada(doc_clip, args, code):
    doc, cid = doc_clip
    base = {"op": "clip.range_effect", "clip_id": cid, "start": SEC, "end": 2 * SEC}
    with pytest.raises(VeditError) as exc:
        apply_edit(doc, {**base, **args})
    assert exc.value.code == code


def test_quitar_un_efecto_que_no_existe(doc_clip):
    with pytest.raises(VeditError) as exc:
        apply_edit(doc_clip[0], {"op": "clip.range_effect_remove", "effect_id": "nada"})
    assert exc.value.code == "timeline.unknown_effect"


# ---- Exportación real -----------------------------------------------------------------------------------------------------


def _rms_db_between(path, t0: float, t1: float) -> float:
    raw = subprocess.run(
        [ff(), "-v", "error", "-ss", str(t0), "-t", str(t1 - t0), "-i", str(path), "-vn", "-ac", "1", "-ar", "48000",
         "-f", "s16le", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    s = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768
    return float(20 * np.log10(np.sqrt(np.mean(s**2)) + 1e-12))


@pytest.mark.integration
def test_la_exportacion_aplica_cada_efecto_solo_en_su_tramo(doc_clip, tmp_path):
    doc, cid = doc_clip
    doc, _ = _edit(doc, op="clip.range_effect", clip_id=cid, start=1 * SEC, end=2 * SEC, kind="color", value={"exposure": 1.5})
    after = next(x for x in _clips(doc) if x["timeline_start"] == 2 * SEC)
    doc, _ = _edit(doc, op="clip.range_effect", clip_id=after["id"], start=3 * SEC, end=4 * SEC, kind="volume", value=-24)
    tail = next(x for x in _clips(doc) if x["timeline_start"] == 4 * SEC)
    doc, _ = _edit(doc, op="clip.range_effect", clip_id=tail["id"], start=4 * SEC, end=6 * SEC, kind="speed", value=2)
    settings = ExportSettings(width=320, height=240, fps=None, encoder="libx264", quality="low", fit="contain")
    report = run_export(build_plan(doc, settings), tmp_path / "exports", tmp_path / "tmp", "tramos")
    assert report["ok"], report["problems"]
    out = report["path"]
    # Color: más claro solo entre 1 y 2 s.
    before, inside, later = (region_mean(out, t, 0.3, 0.3, 0.7, 0.7) for t in (0.5, 1.5, 2.5))
    assert inside > before + 25 and abs(later - before) < 4, (before, inside, later)
    # Volumen: unos −24 dB solo entre 3 y 4 s.
    loud, quiet, loud2 = _rms_db_between(out, 2.2, 2.8), _rms_db_between(out, 3.2, 3.8), _rms_db_between(out, 0.2, 0.8)
    assert abs((loud - quiet) - 24) < 2.5 and abs(loud - loud2) < 1.0, (loud, quiet, loud2)
    # Velocidad: los 2 últimos segundos a 2× duran 1 s → 5 s en total.
    fmt = stream_info(out)["format"]
    assert abs(float(fmt["duration"]) - 5.0) < 0.15, fmt["duration"]


# ---- Comentarios con tramo -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "intent, params, kind",
    [("color", {"adjust": "brighter"}, "color"), ("volume", {"target": "any", "delta_db": -6}, "volume"),
     ("speed", {"factor": 2}, "speed")],
)  # fmt: skip
def test_un_comentario_con_tramo_cambia_solo_ese_tramo(doc_clip, intent, params, kind):
    from vedit_ai.feedback.intents import Interpretation
    from vedit_ai.feedback.planner import Planner, build_proposal
    from vedit_engine import comments

    doc, _cid = doc_clip
    r = comments.add_comment(doc, 1, "cambia esto", "general", 1 * SEC, duration=2 * SEC)
    doc, _ = apply_patch(doc, r.patch)
    comment = comments.listing(doc)[0]
    p = build_proposal(Planner(doc), comment, Interpretation(intent, 0.9, "rules", params=params))
    assert p["status"] == "proposed", p["blocked_reason"]
    [op] = p["ops"]
    assert op["op"] == "clip.range_effect" and op["kind"] == kind
    assert (op["start"], op["end"]) == (1 * SEC, 3 * SEC)
    assert "solo en el tramo" in p["summary"][0]
