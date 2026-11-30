"""Pruebas de los 8 stickers y superposiciones originales (Tarea A3)."""

from __future__ import annotations

import json

import pytest
from p6_helpers import ROOT, ensure_renderer, export, frame_rgb, solid_video
from timeline_helpers import SEC, edit, make_doc

from vedit_core.schemas import validate
from vedit_engine.graphics import instantiate, is_static, validate_scene
from vedit_engine.graphics.scene import walk
from vedit_engine.plugins import PluginCatalog, discover

STICKERS = (
    "builtin.graphics.sticker-arrow-pulse",
    "builtin.graphics.sticker-neon-frame",
    "builtin.graphics.sticker-starburst",
    "builtin.graphics.sticker-speech-bubble",
    "builtin.graphics.sticker-tag-new",
    "builtin.graphics.sticker-tag-offer",
    "builtin.graphics.sticker-rec-hud",
    "builtin.graphics.sticker-check-alert",
)


def test_all_eight_stickers_load_with_spanish_names_and_descriptions():
    """Los 8 stickers se descubren sin errores y tienen nombres y descripciones en español."""
    cat = PluginCatalog(discover(ROOT / "plugins"))
    assert len(STICKERS) >= 8
    for pid in STICKERS:
        rec = cat.get(pid, "graphics_template")
        assert rec.status == "loaded", (pid, rec.errors)
        assert rec.manifest["name"].startswith("Sticker:")
        assert len(rec.manifest["description"]) >= 25


@pytest.mark.parametrize("plugin_id", STICKERS)
@pytest.mark.parametrize("seconds", [0.8, 3.0, 10.0])
@pytest.mark.parametrize("aspect", [16 / 9, 9 / 16])
def test_stickers_validate_against_scene_schema_across_durations_and_aspects(
    plugin_id: str, seconds: float, aspect: float
):
    """Cada sticker genera una escena válida contra `scene.schema.json` y `validate_scene` en 16:9 y 9:16."""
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


def test_stickers_can_be_layered_and_edited_on_timeline(tmp_path):
    """Se pueden añadir varios stickers en pistas gráficas paralelas y personalizar sus parámetros."""
    vid = solid_video(tmp_path / "bg.mp4", "black")
    doc, ids = make_doc({"v": vid}, ["v"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["v"], start=0)

    doc, s1 = edit(
        doc,
        op="graphic.add",
        start=0,
        duration=2 * SEC,
        template={"id": "builtin.graphics.sticker-tag-new", "params": {"label": "¡ESTRENO!"}},
    )
    doc, s2 = edit(
        doc,
        op="graphic.add",
        start=0,
        duration=2 * SEC,
        template={"id": "builtin.graphics.sticker-arrow-pulse", "params": {"target_x": 0.6, "target_y": 0.4}},
    )
    validate("project", doc)
    g_tracks = [t for t in doc["timeline"]["tracks"] if t["kind"] == "graphics"]
    assert len(g_tracks) == 2

    doc, _ = edit(doc, op="graphic.update", clip_id=s1["clip_id"], params={"label": "¡ EXCLUSIVO !"})
    clip_s1 = next(
        c
        for t in g_tracks
        for c in doc["timeline"]["tracks"][0]["clips"] + doc["timeline"]["tracks"][1]["clips"]
        if c["id"] == s1["clip_id"]
    )
    assert any(n.get("text") == "¡ EXCLUSIVO !" for n in clip_s1["scene"]["nodes"])
    assert s2["clip_id"] != s1["clip_id"]


@pytest.mark.integration
def test_real_export_of_sticker_over_video(tmp_path):
    """Exporta con Electron offscreen + FFmpeg real el sticker `builtin.graphics.sticker-check-alert` sobre vídeo."""
    ensure_renderer()
    bg = solid_video(tmp_path / "dark.mp4", "0x080808")
    doc, ids = make_doc({"v": bg}, ["v"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["v"], start=0, duration=2 * SEC)
    doc, _ = edit(
        doc,
        op="graphic.add",
        start=0,
        duration=2 * SEC,
        template={"id": "builtin.graphics.sticker-check-alert", "params": {"label": "APROBADO"}},
    )
    out_path, report, plan = export(doc, tmp_path, "sticker_export")
    assert report["ok"] and plan.summary["scene_clips"] == 1
    mid_frame = frame_rgb(out_path, 1.0).astype(int)
    # En el centro del cuadro se dibuja el círculo verde (#10b981) y la marca blanca
    center_patch = mid_frame[140:200, 290:350]
    assert center_patch[..., 1].max() > 150
