"""Fase 10 · transformaciones del clip (rotación, volteo, recorte y punto de anclaje).

La exportación se compara píxel a píxel con una referencia calculada aquí con la fórmula del modelo (la misma que
aplica la vista previa con CSS): cada punto p de la imagen ajustada (relativo a su centro) va a
P + A + R(rotación)·escala·F(volteo)·(p − A), y el recorte oculta bordes sin mover lo que queda."""

import math
import subprocess

import numpy as np
import pytest
from timeline_helpers import SEC, _raw, edit, make_doc

from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import TimelineError

W, H = 320, 240
SRC_W, SRC_H = 200, 100  # imagen 2:1 → ajustada al lienzo 320×160, centrada


@pytest.fixture(scope="module")
def card(tmp_path_factory):
    """Imagen asimétrica: mitad izquierda roja, derecha azul y un cuadrado verde arriba a la izquierda."""
    path = tmp_path_factory.mktemp("p10") / "card.png"
    graph = (
        f"color=c=red:s={SRC_W}x{SRC_H}:d=1,drawbox=x=100:y=0:w=100:h=100:color=blue:t=fill,"
        "drawbox=x=0:y=0:w=40:h=40:color=lime:t=fill"
    )
    subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", graph, "-frames:v", "1", str(path)],
        check=True,
    )
    rgb = np.frombuffer(_raw(["-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]), dtype=np.uint8)
    return path, rgb.reshape(SRC_H, SRC_W, 3)


def reference(src: np.ndarray, p: dict) -> np.ndarray:
    """Lienzo esperado con la fórmula del modelo (vecino más próximo; fondo negro)."""
    ratio = min(W / SRC_W, H / SRC_H)
    w0, h0 = SRC_W * ratio, SRC_H * ratio
    s = p.get("scale", 1)
    fx = -1 if p.get("flip_h") else 1
    fy = -1 if p.get("flip_v") else 1
    th = math.radians(p.get("rotation", 0))
    ax, ay = (p.get("anchor_x", 0.5) - 0.5) * w0, (p.get("anchor_y", 0.5) - 0.5) * h0
    px_, py_ = p.get("x", 0) * W, p.get("y", 0) * H
    yy, xx = np.mgrid[0:H, 0:W].astype(float)
    qx, qy = xx + 0.5 - W / 2 - px_ - ax, yy + 0.5 - H / 2 - py_ - ay
    # p = A + F·(1/s)·R⁻¹·(q − P − A)
    rx, ry = math.cos(th) * qx + math.sin(th) * qy, -math.sin(th) * qx + math.cos(th) * qy
    ux, uy = ax + fx * rx / s, ay + fy * ry / s
    left, right = p.get("crop_left", 0), p.get("crop_right", 0)
    top, bottom = p.get("crop_top", 0), p.get("crop_bottom", 0)
    inside = (
        (ux >= -w0 / 2 + left * w0) & (ux < w0 / 2 - right * w0) & (uy >= -h0 / 2 + top * h0) & (uy < h0 / 2 - bottom * h0)
    )
    sx = np.clip(((ux + w0 / 2) / w0 * SRC_W).astype(int), 0, SRC_W - 1)
    sy = np.clip(((uy + h0 / 2) / h0 * SRC_H).astype(int), 0, SRC_H - 1)
    out = np.zeros((H, W, 3), dtype=np.uint8)
    out[inside] = src[sy[inside], sx[inside]]
    return out


def exported_frame(doc: dict, tmp_path, name: str, t: float = 0.3) -> np.ndarray:
    st = ExportSettings(W, H, None, "libx264", "high", "contain")
    report = run_export(build_plan(doc, st), tmp_path / name, tmp_path / "t", name)
    assert report["ok"], report["problems"]
    raw = _raw(["-ss", t, "-i", report["path"], "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    return np.frombuffer(raw, dtype=np.uint8).reshape(H, W, 3)


def mismatch(a: np.ndarray, b: np.ndarray) -> float:
    """Fracción de píxeles cuyo color difiere claramente (bordes y submuestreo de color aparte)."""
    return float(np.mean(np.abs(a.astype(int) - b.astype(int)).max(axis=2) > 90))


CASES = {
    "volteo horizontal": {"flip_h": True},
    "volteo vertical": {"flip_v": True},
    "giro de 90 grados": {"rotation": 90},
    "giro de 30 grados con escala y posición": {"rotation": 30, "scale": 0.6, "x": 0.1},
    "recorte en su sitio": {"crop_left": 0.3, "crop_top": 0.2, "y": -0.1},
    # Con el anclaje en el borde izquierdo, la escala y el giro son alrededor de ese borde: la imagen gira hacia la
    # izquierda y el desplazamiento la trae de vuelta al lienzo.
    "giro de 180 grados sobre el borde izquierdo": {
        "anchor_x": 0.0, "anchor_y": 0.5, "scale": 0.5, "rotation": 180, "x": 0.75,
    },  # fmt: skip
    "todo combinado": {
        "flip_v": True, "rotation": -45, "crop_right": 0.25, "anchor_x": 0.8, "anchor_y": 0.2,
        "scale": 0.7, "x": -0.05, "y": 0.08,
    },
}  # fmt: skip


@pytest.mark.integration
@pytest.mark.parametrize("name", list(CASES))
def test_exported_transform_matches_the_model_formula(card, tmp_path, name):
    path, src = card
    doc, ids = make_doc({"card.png": path}, ["card.png"])
    doc, info = edit(doc, op="clip.add", media_id=ids["card.png"], start=0, duration=SEC)
    doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params=CASES[name])
    got = exported_frame(doc, tmp_path, "out")
    expected = reference(src, CASES[name])
    assert mismatch(got, expected) < 0.02, f"{name}: {mismatch(got, expected):.3%} de píxeles distintos"
    assert got.reshape(-1, 3).max(axis=1).mean() > 20  # se ve algo (no es un cuadro negro)


@pytest.mark.integration
def test_animated_rotation_follows_its_keyframes(card, tmp_path):
    path, src = card
    doc, ids = make_doc({"card.png": path}, ["card.png"])
    doc, info = edit(doc, op="clip.add", media_id=ids["card.png"], start=0, duration=SEC)
    cid = info["clip_id"]
    doc, _ = edit(doc, op="clip.update", clip_id=cid, params={"scale": 0.6, "anchor_x": 0.25})
    doc, _ = edit(doc, op="clip.automation.set", clip_id=cid, param="rotation",
                  points=[{"t": 0, "v": 0}, {"t": SEC // 2, "v": 90}])  # fmt: skip
    base = {"scale": 0.6, "anchor_x": 0.25}
    still = exported_frame(doc, tmp_path, "anim", t=0.0)
    turned = exported_frame(doc, tmp_path, "anim2", t=0.8)  # la rotación ya está en 90°
    assert mismatch(still, reference(src, base)) < 0.02
    assert mismatch(turned, reference(src, {**base, "rotation": 90})) < 0.02


# ---- Reglas -----------------------------------------------------------------------------------------------------------


def _image_doc(card_path):
    doc, ids = make_doc({"card.png": card_path}, ["card.png"])
    doc, info = edit(doc, op="clip.add", media_id=ids["card.png"], start=0, duration=SEC)
    return doc, info["clip_id"]


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"rotation": 400}, "timeline.bad_param"),
        ({"flip_h": 1}, "timeline.bad_param"),
        ({"crop_left": 0.95}, "timeline.bad_param"),
        ({"crop_left": 0.5, "crop_right": 0.45}, "timeline.bad_param"),  # deja menos del 10 %
        ({"crop_top": 0.2, "zoom": 1.5}, "timeline.crop_zoom"),
        ({"anchor_x": -0.1}, "timeline.bad_param"),
    ],
)
def test_invalid_transforms_are_rejected(card, params, code):
    doc, cid = _image_doc(card[0])
    with pytest.raises(TimelineError) as exc:
        edit(doc, op="clip.update", clip_id=cid, params=params)
    assert exc.value.code == code


def test_transforms_are_undoable_reset_and_named(card):
    doc, cid = _image_doc(card[0])
    from vedit_engine.timeline import apply_edit

    r = apply_edit(doc, {"op": "clip.update", "clip_id": cid, "params": {"rotation": 45, "flip_h": True}})
    assert r.label == "Ajustar rotación, volteo"
    doc2, _ = edit(doc, op="clip.update", clip_id=cid, params={"rotation": 45, "crop_left": 0.1})
    doc3, _ = edit(doc2, op="clip.update", clip_id=cid, params={"rotation": None, "crop_left": None})
    assert "rotation" not in doc3["timeline"]["tracks"][0]["clips"][0]["params"]


def test_a_transition_refuses_rotated_or_cropped_clips(card):
    doc, cid = _image_doc(card[0])
    doc, info = edit(doc, op="clip.add", media_id=doc["media"][0]["id"], start=SEC, duration=SEC,
                     track_id=doc["timeline"]["tracks"][0]["id"])  # fmt: skip
    doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params={"rotation": 10})
    with pytest.raises(TimelineError) as exc:
        edit(doc, op="transition.set", clip_id=info["clip_id"], plugin="builtin.transition.crossfade", duration=SEC // 2)
    assert exc.value.code in ("timeline.transition_conflict", "timeline.bad_transition")
