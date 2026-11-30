"""Fase 14: recursos creativos originales (curvas Bézier/cúbicas en keyframes, texto curvo en escenas,
nuevos plugins de efectos/transiciones/gráficos y plantillas de pantalla dividida)."""

from __future__ import annotations

import pytest
from p6_helpers import export, frame_rgb, pattern_video, solid_video
from timeline_helpers import SEC, edit, make_doc

from vedit_core.errors import VeditError
from vedit_engine import automation
from vedit_engine.graphics import anim as scene_anim
from vedit_engine.graphics import scene as scene_mod
from vedit_engine.plugins.catalog import PluginCatalog


def test_cubic_and_bezier_keyframe_easings():
    """Las curvas cúbicas y Bézier cumplen los extremos (0 y 1), la simetría en 0,5 y generan expresiones FFmpeg válidas."""
    for kind in ("ease_in_cubic", "ease_out_cubic", "ease_in_out_cubic", "bezier"):
        assert automation.ease(0.0, kind) == pytest.approx(0.0)
        assert automation.ease(1.0, kind) == pytest.approx(1.0)
        assert scene_anim.ease(0.0, kind) == pytest.approx(0.0)
        assert scene_anim.ease(1.0, kind) == pytest.approx(1.0)
    assert automation.ease(0.5, "ease_in_cubic") == pytest.approx(0.125)
    assert automation.ease(0.5, "ease_out_cubic") == pytest.approx(0.875)
    assert automation.ease(0.5, "ease_in_out_cubic") == pytest.approx(0.5)
    assert automation.ease(0.5, "bezier") == pytest.approx(0.5)
    # En u = 0,25 la curva Bézier quintic (6u^5 - 15u^4 + 10u^3) es más suave en el arranque que la cuadrática
    assert automation.ease(0.25, "bezier") == pytest.approx(0.103515625)

    pts = [
        {"t": 0, "v": 0.0, "ease": "bezier"},
        {"t": 2 * SEC, "v": 1.0, "ease": "ease_in_out_cubic"},
        {"t": 4 * SEC, "v": 0.2, "ease": "linear"},
    ]
    automation.validate({"opacity": pts}, 4 * SEC)
    assert automation.value_at(pts, SEC) == pytest.approx(0.5)
    assert automation.value_at(pts, 3 * SEC) == pytest.approx(0.6)
    sampled = automation.sample(pts, 4 * SEC, 10)
    assert len(sampled) == 40
    assert sampled[0] == pytest.approx(0.0)
    expr = automation.ffmpeg_expr(pts)
    assert "10+" in expr and "if(lt(" in expr
    sliced = automation.slice_points(pts, SEC // 2, 3 * SEC)
    assert sliced[0]["t"] == 0 and sliced[-1]["t"] == 2 * SEC + SEC // 2


def test_curved_text_scene_validation_and_templates():
    """El motor de escenas admite `curve` fijo y animado en nodos de texto y carga las nuevas plantillas builtin."""
    cat = PluginCatalog.load()
    curved_rec = cat.get("builtin.graphics.curved-title", "graphics_template")
    badge_rec = cat.get("builtin.graphics.badge", "graphics_template")
    assert curved_rec.status == "loaded"
    assert badge_rec.status == "loaded"

    scene = {
        "schema_version": 1,
        "nodes": [
            {
                "id": "arc",
                "type": "text",
                "text": "ARCO CREATIVO",
                "curve": 0.45,
                "keys": {
                    "curve": [
                        {"t": 0, "v": -0.5, "ease": "bezier"},
                        {"t": SEC, "v": 0.5, "ease": "ease_in_out_cubic"},
                    ]
                },
            }
        ],
    }
    scene_mod.validate_scene(scene)
    assert not scene_mod.is_static(scene, 0, SEC)

    bad = {"schema_version": 1, "nodes": [{"id": "arc", "type": "text", "text": "X", "curve": 1.5}]}
    with pytest.raises(VeditError) as exc:
        scene_mod.validate_scene(bad)
    assert exc.value.code == "scene.bad_value"


def test_new_phase14_effects_and_transitions_catalog():
    """Los nuevos efectos y transiciones declarativos de Fase 14 están cargados y generan filtros FFmpeg válidos."""
    cat = PluginCatalog.load()
    fx_vignette, alpha = cat.effect_filter("builtin.effect.vignette", {"angle": 0.6})
    assert fx_vignette == "vignette=angle=0.6" and not alpha

    fx_lens, _ = cat.effect_filter("builtin.effect.lens-correction", {"k1": -0.2, "k2": 0.05})
    assert fx_lens == "lenscorrection=k1=-0.2:k2=0.05"

    fx_hold, _ = cat.effect_filter("builtin.effect.color-hold", {"color": "#ff0000", "similarity": 0.25, "blend": 0.1})
    assert fx_hold == "colorhold=color=0xFF0000:similarity=0.25:blend=0.1"

    fx_temp, _ = cat.effect_filter("builtin.effect.temperature", {"temperature": 4500, "mix": 0.8})
    assert fx_temp == "colortemperature=temperature=4500:mix=0.8"

    for tr_id, tr_name in (
        ("builtin.transition.circleopen", "circleopen"),
        ("builtin.transition.circleclose", "circleclose"),
        ("builtin.transition.dissolve", "dissolve"),
    ):
        flt = cat.transition_filter(tr_id, {}, "0.5")
        assert f"xfade=transition={tr_name}:duration=0.5" in flt


def test_split_screen_layouts_and_export(tmp_path):
    """`clip.split_screen` apila clips en pistas de vídeo paralelas, los agrupa, aplica recorte/posición y exporta."""
    red = solid_video(tmp_path / "red.mp4", "red")
    blue = solid_video(tmp_path / "blue.mp4", "blue")
    doc, ids = make_doc({"r": red, "b": blue}, ["r", "b"])
    # Añadimos dos clips uno detrás de otro en la misma pista
    doc, c1 = edit(doc, op="clip.add", media_id=ids["r"], start=0, duration=2 * SEC)
    doc, c2 = edit(doc, op="clip.add", media_id=ids["b"], start=2 * SEC, duration=2 * SEC)

    # Aplicamos pantalla dividida lado a lado (2h)
    doc, info = edit(doc, op="clip.split_screen", clip_ids=[c1["clip_id"], c2["clip_id"]], layout="2h")
    assert info["group"]
    video_tracks = [t for t in doc["timeline"]["tracks"] if t["kind"] == "video"]
    assert len(video_tracks) == 2
    by_id = {c["id"]: c for t in video_tracks for c in t["clips"]}
    clip_a = by_id[c1["clip_id"]]
    clip_b = by_id[c2["clip_id"]]
    assert clip_a["timeline_start"] == 0 and clip_b["timeline_start"] == 0
    assert clip_a["group"] == clip_b["group"] == info["group"]
    assert clip_a["params"]["x"] == -0.25 and clip_a["params"]["crop_left"] == 0.25
    assert clip_b["params"]["x"] == 0.25 and clip_b["params"]["crop_right"] == 0.25

    # Exportamos y comprobamos que la mitad izquierda es roja y la derecha azul
    out, _, _ = export(doc, tmp_path, "split2h")
    rgb = frame_rgb(out, 0.5)
    h, w, _ = rgb.shape
    left_pixel = rgb[h // 2, w // 4]
    right_pixel = rgb[h // 2, (3 * w) // 4]
    assert left_pixel[0] > 180 and left_pixel[2] < 50  # rojo a la izquierda
    assert right_pixel[2] > 180 and right_pixel[0] < 50  # azul a la derecha

    # Restablecer pantalla completa limpia x, y, scale y recortes
    doc, _ = edit(doc, op="clip.split_screen", clip_ids=[c1["clip_id"], c2["clip_id"]], layout="reset")
    for tr in doc["timeline"]["tracks"]:
        for c in tr["clips"]:
            assert not any(k in c.get("params", {}) for k in ("x", "y", "scale", "crop_left", "crop_right"))


def test_split_screen_4grid_and_validation(tmp_path):
    """Cuadrícula 2×2 con 4 clips y validación del número de clips por diseño."""
    pat = pattern_video(tmp_path / "pat.mp4")
    doc, ids = make_doc({"p": pat}, ["p"])
    cids = []
    for i in range(4):
        doc, info = edit(doc, op="clip.add", media_id=ids["p"], start=i * SEC, duration=SEC)
        cids.append(info["clip_id"])

    with pytest.raises(VeditError):
        edit(doc, op="clip.split_screen", clip_ids=cids[:2], layout="4grid")

    doc, info = edit(doc, op="clip.split_screen", clip_ids=cids, layout="4grid")
    coords = []
    for tr in doc["timeline"]["tracks"]:
        for c in tr["clips"]:
            if c["id"] in cids:
                coords.append((c["params"]["x"], c["params"]["y"], c["params"]["scale"]))
    assert sorted(coords) == [
        (-0.25, -0.25, 0.5),
        (-0.25, 0.25, 0.5),
        (0.25, -0.25, 0.5),
        (0.25, 0.25, 0.5),
    ]


def test_real_export_of_new_effects_transitions_and_bezier_keyframes(tmp_path):
    """Exporta con FFmpeg real un montaje con `vignette`, transición `circleopen` y keyframes `bezier`."""
    red = solid_video(tmp_path / "red.mp4", "red")
    blue = solid_video(tmp_path / "blue.mp4", "blue")
    doc, ids = make_doc({"r": red, "b": blue}, ["r", "b"])
    doc, c1 = edit(doc, op="clip.add", media_id=ids["r"], start=0, duration=SEC)
    doc, c2 = edit(doc, op="clip.add", media_id=ids["b"], start=SEC, duration=SEC)
    doc, c3 = edit(doc, op="clip.add", media_id=ids["r"], start=2 * SEC, duration=SEC)
    doc, _ = edit(
        doc,
        op="clip.update",
        clip_id=c1["clip_id"],
        params={"effects": [{"plugin": "builtin.effect.vignette", "params": {"angle": 0.8}}]},
    )
    doc, _ = edit(
        doc,
        op="transition.set",
        clip_id=c2["clip_id"],
        plugin="builtin.transition.circleopen",
        duration=SEC // 5,
    )
    doc, _ = edit(
        doc,
        op="clip.automation.set",
        clip_id=c3["clip_id"],
        param="opacity",
        points=[{"t": 0, "v": 0.3, "ease": "bezier"}, {"t": SEC, "v": 1.0, "ease": "linear"}],
    )
    out, _, _ = export(doc, tmp_path, "creative_full")
    rgb_start = frame_rgb(out, 0.2)
    h, w, _ = rgb_start.shape
    # En la viñeta el centro es más brillante que la esquina
    assert int(rgb_start[h // 2, w // 2, 0]) > int(rgb_start[2, 2, 0]) + 20

