"""Pruebas del nodo de escena `path` (pluma / trazados libres, Tarea A6).

Comprueba:
1. Validación contra `schemas/scene.schema.json` y `validate_scene()` (puntos rectos, curvas Bézier con `in_x/in_y/out_x/out_y`,
   trazado abierto y cerrado, relleno `fill`, contorno `stroke`, animación de `draw`, y rechazo de entradas inválidas).
2. Detección de escenas estáticas frente a animadas con `draw` en `is_static`.
3. Renderizado golden con Electron offscreen (`render_frames(SceneJob(..., verify=True))`):
   - Trazado abierto con curvas Bézier y contorno.
   - Trazado cerrado con curvas Bézier, relleno y contorno.
   - Animación progresiva `draw` (`0.0`, `0.35`, `0.70`, `1.0`) comprobando que el número de píxeles dibujados crece
     monótonamente y que el `<canvas>` del visor y el `OffscreenCanvas` de la exportación dan **0 píxeles distintos**
     (`mismatched_pixels == 0`, `max_channel_diff == 0`).
4. Exportación real de vídeo con FFmpeg superponiendo una escena con trazados `path` sobre un clip de vídeo.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from p6_helpers import ensure_renderer, export, frame_rgb, png_rgba, solid_video
from timeline_helpers import SEC, edit, make_doc

from vedit_core.errors import VeditError
from vedit_core.schemas import SchemaValidationError, validate
from vedit_engine.graphics import SceneJob, is_static, render_frames, validate_scene


def _open_bezier_scene() -> dict:
    return {
        "schema_version": 1,
        "nodes": [
            {
                "id": "onda_abierta",
                "type": "path",
                "x": 0.5,
                "y": 0.35,
                "closed": False,
                "stroke": {"color": "#38bdf8", "width": 0.025},
                "points": [
                    {"x": -0.35, "y": 0.0, "out_x": -0.20, "out_y": -0.22},
                    {"x": 0.0, "y": 0.0, "in_x": -0.12, "in_y": 0.22, "out_x": 0.12, "out_y": -0.22},
                    {"x": 0.35, "y": 0.0, "in_x": 0.20, "in_y": 0.22},
                ],
                "keys": {
                    "draw": [
                        {"t": 0, "v": 0.0, "ease": "linear"},
                        {"t": SEC, "v": 1.0, "ease": "linear"},
                    ]
                },
            }
        ],
    }


def _closed_filled_scene() -> dict:
    return {
        "schema_version": 1,
        "nodes": [
            {
                "id": "gota_cerrada",
                "type": "path",
                "x": 0.5,
                "y": 0.55,
                "closed": True,
                "fill": "#f43f5e",
                "stroke": {"color": "#ffffff", "width": 0.02},
                "points": [
                    {"x": 0.0, "y": -0.25, "out_x": 0.18, "out_y": -0.10, "in_x": -0.18, "in_y": -0.10},
                    {"x": 0.22, "y": 0.12, "in_x": 0.24, "in_y": -0.04, "out_x": 0.20, "out_y": 0.26},
                    {"x": 0.0, "y": 0.26, "in_x": 0.10, "in_y": 0.26, "out_x": -0.10, "out_y": 0.26},
                    {"x": -0.22, "y": 0.12, "in_x": -0.20, "in_y": 0.26, "out_x": -0.24, "out_y": -0.04},
                ],
            }
        ],
    }


def test_path_node_schema_and_semantic_validation():
    for sc in (_open_bezier_scene(), _closed_filled_scene()):
        validate("scene", sc)
        validate_scene(sc)

    assert not is_static(_open_bezier_scene(), 0, SEC)
    assert is_static(_closed_filled_scene(), 0, SEC)

    # Menos de 2 puntos debe fallar en esquema y en validador semántico
    bad_too_few = {
        "schema_version": 1,
        "nodes": [{"id": "p1", "type": "path", "points": [{"x": 0.0, "y": 0.0}]}],
    }
    with pytest.raises(SchemaValidationError):
        validate("scene", bad_too_few)
    with pytest.raises(VeditError) as exc:
        validate_scene(bad_too_few)
    assert exc.value.code == "scene.bad_value"

    # Coordenada fuera de rango [-20, 20]
    bad_range = {
        "schema_version": 1,
        "nodes": [
            {
                "id": "p2",
                "type": "path",
                "points": [{"x": 0.0, "y": 0.0}, {"x": 25.0, "y": 0.0}],
            }
        ],
    }
    with pytest.raises(VeditError) as exc2:
        validate_scene(bad_range)
    assert exc2.value.code == "scene.bad_value"

    # Propiedad desconocida dentro de un punto
    bad_pt_key = {
        "schema_version": 1,
        "nodes": [
            {
                "id": "p3",
                "type": "path",
                "points": [{"x": 0.0, "y": 0.0, "z": 1.0}, {"x": 0.2, "y": 0.2}],
            }
        ],
    }
    with pytest.raises(SchemaValidationError):
        validate("scene", bad_pt_key)
    with pytest.raises(VeditError):
        validate_scene(bad_pt_key)


@pytest.mark.integration
def test_path_electron_golden_preview_vs_export_and_draw_progression(tmp_path: Path):
    """Compara el lienzo `<canvas>` del visor frente al `OffscreenCanvas` de exportación y verifica `draw`."""
    ensure_renderer()

    # 1. Escena con trazado abierto animado con `draw` en 4 instantes: 0%, 35%, 70%, 100%
    open_sc = _open_bezier_scene()
    times = [0, int(0.35 * SEC), int(0.70 * SEC), SEC]
    out_open = render_frames(SceneJob(open_sc, 320, 180, times, verify=True), tmp_path / "open_frames")
    rep_open = json.loads((out_open / "report.json").read_text(encoding="utf-8"))
    assert rep_open["compared"] == 4
    assert rep_open["mismatched_pixels"] == 0
    assert rep_open["max_channel_diff"] == 0

    alphas = [int((png_rgba(out_open / f"frame_{i:06d}.png")[:, :, 3] > 16).sum()) for i in range(4)]
    assert alphas[0] == 0
    assert 0 < alphas[1] < alphas[2] < alphas[3]

    # 2. Escena con trazado cerrado (relleno coral + contorno blanco)
    closed_sc = _closed_filled_scene()
    out_closed = render_frames(SceneJob(closed_sc, 320, 180, [0], verify=True), tmp_path / "closed_frames")
    rep_closed = json.loads((out_closed / "report.json").read_text(encoding="utf-8"))
    assert rep_closed["compared"] == 1
    assert rep_closed["mismatched_pixels"] == 0
    assert rep_closed["max_channel_diff"] == 0

    arr = png_rgba(out_closed / "frame_000000.png")
    # El centro del nodo (x=0.5*320=160, y=0.55*180=99) debe tener el color de relleno #f43f5e (R>220, G<90, B<120, A=255)
    center_px = arr[99, 160]
    assert center_px[0] > 220 and center_px[1] < 90 and center_px[3] == 255
    # También debe haber píxeles blancos del contorno (#ffffff)
    white_mask = (arr[:, :, 0] > 245) & (arr[:, :, 1] > 245) & (arr[:, :, 2] > 245) & (arr[:, :, 3] > 245)
    assert int(white_mask.sum()) > 100


@pytest.mark.integration
def test_path_scene_full_video_export(tmp_path: Path):
    """Exporta un proyecto con una pista gráfica que contiene un trazado abierto y uno cerrado."""
    ensure_renderer()
    bg = solid_video(tmp_path / "bg.mp4", "#111827", w=320, h=180, dur=2)
    doc, _ = make_doc({"bg": bg}, ["bg"])
    combined_scene = {
        "schema_version": 1,
        "nodes": _closed_filled_scene()["nodes"] + _open_bezier_scene()["nodes"],
    }
    doc, _ = edit(
        doc,
        op="graphic.add",
        start=0,
        duration=2 * SEC,
        scene=combined_scene,
    )
    out_mp4, rep, _ = export(doc, tmp_path, name="path_export", w=320, h=180)
    assert rep["ok"] and not rep["problems"]
    assert out_mp4.stat().st_size > 2_000
    rgb = frame_rgb(out_mp4, 1.0)
    # En t=1,0 s el centro del nodo cerrado tiene el relleno coral sobre el fondo oscuro #111827
    assert int(rgb[99, 160, 0]) > 180 and int(rgb[99, 160, 1]) < 110
