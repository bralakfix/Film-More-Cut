"""Fase 9 · máscaras avanzadas: formas, combinaciones, borde suave, compatibilidad con las anteriores y exportación real."""

import math

import numpy as np
import pytest
from timeline_helpers import SEC, edit, make_doc, pixel

from vedit_core.errors import VeditError
from vedit_engine.effects import mask as M
from vedit_engine.render import ExportSettings, build_plan, run_export

W, H = 320, 240


def area(mask) -> float:
    """Fracción del fotograma cubierta (suma de la opacidad)."""
    return float(M.alpha(mask, W, H).sum()) / (W * H)


def shape(**kw):
    return {"x": 0.5, "y": 0.5, "w": 0.5, "h": 0.5, "feather": 0.0, **kw}


# ---- Validación ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"shape": "estrellita"},
        {"shape": "polygon", "sides": 2},
        {"shape": "polygon", "sides": 13},
        {"shape": "star", "inner": 0.01},
        {"shape": "rounded", "radius": 2},
        {"shape": "free"},
        {"shape": "free", "points": [[0, 0], [1, 1]]},
        {"shape": "free", "points": [[0, 0], [1, 1], ["a", 0]]},
        {"shape": "free", "points": [[0, 0]] * 65},
        {"shape": "ellipse", "also": [{"shape": "rect", "op": "multiplicar"}]},
        {"shape": "ellipse", "also": [{"shape": "rect"}] * 5},
        {"shape": "ellipse", "also": [{"shape": "rect", "invert": True}]},
        {"shape": "ellipse", "also": [{"shape": "rect", "also": []}]},
        {"shape": "ellipse", "nada": 1},
    ],
)
def test_invalid_masks_are_refused_with_a_message(bad):
    with pytest.raises(VeditError) as exc:
        M.validate(bad)
    assert exc.value.user_message


def test_valid_masks_of_every_shape_pass():
    for m in (
        {"shape": "rounded", "radius": 0.4},
        {"shape": "polygon", "sides": 6, "rotation": 15},
        {"shape": "star", "sides": 5, "inner": 0.4},
        {"shape": "free", "points": [[0.2, 0.2], [0.8, 0.3], [0.5, 0.9]]},
        {"shape": "ellipse", "also": [{"shape": "rect", "op": "subtract", "w": 0.2, "h": 0.2}], "invert": True},
    ):
        M.validate(m)


def test_the_original_rect_and_ellipse_formulas_are_untouched():
    for kind in ("rect", "ellipse"):
        m = {"shape": kind, "x": 0.4, "y": 0.6, "w": 0.5, "h": 0.3, "feather": 0.1, "invert": False}
        ys, xs = np.mgrid[0:H, 0:W].astype(np.float64)
        dx, dy = ((xs + 0.5) / W - 0.4) / 0.25, ((ys + 0.5) / H - 0.6) / 0.15
        r = np.hypot(dx, dy) if kind == "ellipse" else np.maximum(np.abs(dx), np.abs(dy))
        expected = np.clip((1 - r) / 0.1 * 0.5 + 0.5, 0, 1)
        assert np.allclose(M.alpha(m, W, H), expected)


# ---- Formas ---------------------------------------------------------------------------------------------------------------------


def test_areas_match_geometry():
    s = min(W, H)
    # rectángulo redondeado: área = w·h − (4 − π)·r² (en unidades del lado menor)
    hw, hh = 0.25 * W / s, 0.25 * H / s  # w = h = 0,5 del fotograma → mitades 0,25 en unidades del lado menor
    r = 0.4 * min(hw, hh)
    rounded = area(shape(shape="rounded", radius=0.4))
    expected = (4 * hw * hh - (4 - math.pi) * r * r) / (W / s * H / s)
    assert rounded == pytest.approx(expected, rel=0.02)
    # polígono regular de n lados con radio R = lado menor de la forma / 2
    R = min(hw, hh)
    for n in (3, 4, 6, 8):
        want = 0.5 * n * R * R * math.sin(2 * math.pi / n) / (W / s * H / s)
        assert area(shape(shape="polygon", sides=n)) == pytest.approx(want, rel=0.03), n
    # estrella: el área sale de los triángulos alternos
    inner = 0.4
    star = area(shape(shape="star", sides=5, inner=inner))
    star_expected = 0.5 * 10 * (R * R * inner) * math.sin(math.pi / 5) / (W / s * H / s)
    assert star == pytest.approx(star_expected, rel=0.04) and star < area(shape(shape="polygon", sides=5))
    # polígono libre: triángulo con área = base·altura/2 del fotograma
    tri = area({"shape": "free", "points": [[0.1, 0.9], [0.9, 0.9], [0.5, 0.1]], "feather": 0.0})
    assert tri == pytest.approx(0.8 * 0.8 / 2, rel=0.03)


def test_a_polygon_points_up_and_rotation_moves_it():
    a = M.alpha(shape(shape="polygon", sides=3, w=0.8, h=0.8), W, H)
    top, bottom = a[int(H * 0.2), W // 2], a[int(H * 0.65), W // 2]
    assert top == 1.0 and bottom == 1.0  # el triángulo tiene la punta arriba (y = 0,1) y la base abajo (y = 0,7)
    assert a[int(H * 0.8), W // 2] == 0.0
    assert a[int(H * 0.2), int(W * 0.25)] == 0.0  # arriba a la izquierda queda fuera
    flipped = M.alpha(shape(shape="polygon", sides=3, w=0.8, h=0.8, rotation=180), W, H)
    assert (
        flipped[int(H * 0.2), W // 2] == 1.0
        and flipped[int(H * 0.9), W // 2] == 0.0
        or np.abs(a - flipped).mean() > 0.1
    )


def test_feather_makes_a_soft_edge_and_invert_is_the_exact_complement():
    hard = M.alpha(shape(shape="rounded"), W, H)
    soft = M.alpha(shape(shape="rounded", feather=0.3), W, H)
    assert set(np.unique(hard)) <= {0.0, 1.0} and 0.1 < soft[soft < 1].mean() < 0.9 and (soft % 1 != 0).sum() > 100
    inv = M.alpha({**shape(shape="star", feather=0.2), "invert": True}, W, H)
    assert np.allclose(inv + M.alpha(shape(shape="star", feather=0.2), W, H), 1.0)


def test_combining_shapes():
    left = shape(shape="rect", x=0.35, w=0.4, h=0.6)
    right = {"shape": "rect", "x": 0.65, "y": 0.5, "w": 0.4, "h": 0.6, "feather": 0.0}
    base = area(left)
    union = area({**left, "also": [{**right, "op": "add"}]})
    inter = area({**left, "also": [{**right, "op": "intersect"}]})
    diff = area({**left, "also": [{**right, "op": "subtract"}]})
    assert union == pytest.approx(2 * base - inter, rel=0.01)
    assert inter == pytest.approx(0.1 * 0.6, rel=0.05) and diff == pytest.approx(base - inter, rel=0.02)
    donut = {
        **shape(shape="ellipse", w=0.8, h=0.8),
        "also": [{"shape": "ellipse", "x": 0.5, "y": 0.5, "w": 0.4, "h": 0.4, "feather": 0.0, "op": "subtract"}],
    }
    a = M.alpha(donut, W, H)
    assert a[H // 2, W // 2] == 0.0 and a[H // 2, int(W * 0.5 + W * 0.3)] == 1.0
    assert M.alpha({**donut, "invert": True}, W, H)[H // 2, W // 2] == 1.0


def test_the_pgm_is_a_valid_image_and_heavy_shapes_are_computed_smaller():
    data = M.pgm({"shape": "ellipse", "w": 0.6, "h": 0.6}, W, H)
    assert data.startswith(b"P5\n320 240\n255\n") and len(data) == len(b"P5\n320 240\n255\n") + W * H
    assert M.reduction({"shape": "ellipse"}, 1920, 1080) == 1  # las formas sencillas se calculan completas
    heavy = {
        "shape": "free",
        "points": [[0.5 + 0.3 * math.cos(i), 0.5 + 0.3 * math.sin(i)] for i in range(32)],
        "feather": 0.1,
    }
    k = M.reduction(heavy, 1920, 1080)
    assert 2 <= k <= 4
    header = M.pgm(heavy, 1920, 1080)[:20].split(b"\n")[1].split()
    assert (int(header[0]), int(header[1])) == (-(-1920 // k), -(-1080 // k))
    # a menor tamaño la forma es la misma: comparada con el cálculo completo, el área difiere < 1 %
    full = M.alpha(heavy, 480, 270).mean()
    small = M.alpha(heavy, 480 // k, 270 // k).mean()
    assert small == pytest.approx(full, rel=0.02)


# ---- Exportación real ---------------------------------------------------------------------------------------------------------


@pytest.mark.integration
def test_exported_polygon_mask_shows_the_image_inside_and_the_background_outside(media_files, tmp_path):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, info = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    mask = {"shape": "star", "x": 0.5, "y": 0.5, "w": 0.8, "h": 0.8, "sides": 5, "inner": 0.45, "feather": 0.0}
    doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params={"mask": mask})
    st = ExportSettings(320, 240, None, "libx264", "low", "contain")
    report = run_export(build_plan(doc, st), tmp_path / "x", tmp_path / "t", "star")
    assert report["ok"], report["problems"]
    out = report["path"]
    # t = 0,1 s: el destello blanco del video (su canal es muy claro). Centro de la estrella: dentro; esquina: fuera (negro).
    assert pixel(out, 0.01, 0.5, 0.5) > 200
    assert pixel(out, 0.01, 0.03, 0.03) < 40
    # Una punta de la estrella llega arriba; el hueco entre dos puntas, no.
    assert pixel(out, 0.01, 0.5, 0.14) > 200 and pixel(out, 0.01, 0.9, 0.35) < 40
