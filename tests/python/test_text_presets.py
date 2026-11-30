"""Pruebas de los 6 presets de animación de texto (Tarea A2)."""

from __future__ import annotations

import json

import pytest
from p6_helpers import ROOT, ensure_renderer, export, frame_rgb, solid_video
from timeline_helpers import SEC, edit, make_doc

from vedit_core.schemas import validate
from vedit_engine.graphics import instantiate, is_static, validate_scene
from vedit_engine.graphics.scene import walk
from vedit_engine.plugins import PluginCatalog, discover

TEXT_PRESETS = (
    "builtin.graphics.text-fade-slide",
    "builtin.graphics.text-bounce",
    "builtin.graphics.text-typewriter",
    "builtin.graphics.text-word-cascade",
    "builtin.graphics.text-kinetic-box",
    "builtin.graphics.text-wave-arc",
)


def test_all_six_text_presets_load_and_have_spanish_descriptions():
    """Los 6 presets de animación de texto se descubren en el catálogo sin errores y tienen metadatos en español."""
    cat = PluginCatalog(discover(ROOT / "plugins"))
    for pid in TEXT_PRESETS:
        rec = cat.get(pid, "graphics_template")
        assert rec.status == "loaded", (pid, rec.errors)
        assert rec.manifest["name"].startswith("Texto:")
        assert len(rec.manifest["description"]) >= 20


@pytest.mark.parametrize("plugin_id", TEXT_PRESETS)
@pytest.mark.parametrize("seconds", [0.8, 3.0, 12.0])
@pytest.mark.parametrize("aspect", [16 / 9, 9 / 16])
def test_text_presets_validate_against_scene_schema_across_durations_and_aspects(
    plugin_id: str, seconds: float, aspect: float
):
    """Cada preset genera una escena válida contra `scene.schema.json` y `validate_scene` en 3 duraciones y en 16:9 y 9:16."""
    cat = PluginCatalog(discover(ROOT / "plugins"))
    rec = cat.get(plugin_id, "graphics_template")
    raw = json.loads(rec.read_file(rec.entry["scene"]))
    dur_flicks = round(seconds * SEC)
    scene = instantiate(raw, rec.config_schema, None, aspect=aspect, duration=dur_flicks, plugin_id=plugin_id)

    validate("scene", scene)
    validate_scene(scene)
    assert not is_static(scene, 0, dur_flicks)

    for node, _ in walk(scene["nodes"]):
        for pts in (node.get("keys") or {}).values():
            assert all(0 <= p["t"] <= dur_flicks for p in pts)
            assert [p["t"] for p in pts] == sorted(p["t"] for p in pts)


def test_text_presets_can_be_added_and_updated_on_timeline(tmp_path):
    """Los presets se añaden como clips gráficos en la línea de tiempo y aceptan personalización de parámetros."""
    vid = solid_video(tmp_path / "bg.mp4", "black")
    doc, ids = make_doc({"v": vid}, ["v"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["v"], start=0)

    doc, info = edit(
        doc,
        op="graphic.add",
        start=0,
        duration=3 * SEC,
        template={
            "id": "builtin.graphics.text-word-cascade",
            "params": {"word_1": "UNO", "word_2": "DOS", "word_3": "TRES"},
        },
    )
    validate("project", doc)
    g_tracks = [t for t in doc["timeline"]["tracks"] if t["kind"] == "graphics"]
    assert len(g_tracks) == 1
    texts = [n["text"] for n in g_tracks[0]["clips"][0]["scene"]["nodes"] if n["type"] == "text"]
    assert texts == ["UNO", "DOS", "TRES"]

    doc, _ = edit(
        doc,
        op="graphic.update",
        clip_id=info["clip_id"],
        params={"word_3": "¡LISTO!"},
    )
    texts_after = [n["text"] for n in doc["timeline"]["tracks"][0]["clips"][0]["scene"]["nodes"] if n["type"] == "text"]
    assert texts_after == ["UNO", "DOS", "¡LISTO!"]


@pytest.mark.integration
def test_real_export_of_text_preset_over_video(tmp_path):
    """Exporta con Electron offscreen + FFmpeg real el preset `builtin.graphics.text-kinetic-box` sobre un vídeo."""
    ensure_renderer()
    bg = solid_video(tmp_path / "dark.mp4", "0x101010")
    doc, ids = make_doc({"v": bg}, ["v"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["v"], start=0, duration=2 * SEC)
    doc, _ = edit(
        doc,
        op="graphic.add",
        start=0,
        duration=2 * SEC,
        template={
            "id": "builtin.graphics.text-kinetic-box",
            "params": {"title": "PRUEBA REAL", "box_color": "#e11d48", "text_color": "#ffffff"},
        },
    )
    out_path, report, plan = export(doc, tmp_path, "kinetic_export")
    assert report["ok"] and plan.summary["scene_clips"] == 1
    mid_frame = frame_rgb(out_path, 1.0).astype(int)
    # En t = 1,0 s la caja roja (#e11d48) y el texto blanco están desplegados en la banda central
    center_band = mid_frame[150:210, 160:480]
    assert center_band[..., 0].max() > 180 and center_band.mean() > 35
