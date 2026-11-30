"""Tarea C2: curva Bézier editable en los keyframes de clip (`ease: "custom"`, `curve: [x1, y1, x2, y2]`, como
`cubic-bezier` de CSS). Se comprueba la fórmula con valores de referencia, la validación, el error de la versión para
FFmpeg (tramos lineales), cortar un clip a mitad de curva y una exportación real."""

import subprocess

import numpy as np
import pytest
from timeline_helpers import SEC, edit, make_doc

from vedit_engine import automation
from vedit_engine.color.analysis import extract_frame
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import TimelineError

EASE = [0.25, 0.1, 0.25, 1.0]  # `ease` de CSS
BOUNCE = [0.34, 1.56, 0.64, 1.0]  # se pasa del final y vuelve


def test_cubic_bezier_matches_css_reference_values():
    assert automation.cubic_bezier(0.5, EASE) == pytest.approx(0.8024, abs=1e-3)  # valor publicado de `ease` en 0,5
    assert automation.cubic_bezier(0.5, [0.42, 0, 1, 1]) == pytest.approx(0.3153, abs=1e-3)  # `ease-in`
    for u in np.linspace(0, 1, 11):
        assert automation.cubic_bezier(u, [0, 0, 1, 1]) == pytest.approx(u, abs=1e-6)  # recta
    assert automation.cubic_bezier(0, BOUNCE) == pytest.approx(0) and automation.cubic_bezier(1, BOUNCE) == pytest.approx(1)
    assert max(automation.cubic_bezier(u, BOUNCE) for u in np.linspace(0, 1, 101)) > 1.05  # rebote
    steep = [0.9, 0.0, 0.1, 1.0]  # tangente casi vertical en el centro: Newton cae a bisección y sigue siendo monótona
    vals = [automation.cubic_bezier(u, steep) for u in np.linspace(0, 1, 201)]
    assert all(b >= a - 1e-9 for a, b in zip(vals, vals[1:], strict=False))


def test_custom_curve_is_validated(media_files):
    doc, ids = make_doc({"a": media_files["frame.png"]}, ["a"])
    doc, info = edit(doc, op="clip.add", media_id=ids["a"], start=0, duration=2 * SEC)
    cid = info["clip_id"]
    good = [{"t": 0, "v": 0, "ease": "custom", "curve": EASE}, {"t": SEC, "v": 1}]
    doc2, _ = edit(doc, op="clip.automation.set", clip_id=cid, param="opacity", points=good)
    stored = doc2["timeline"]["tracks"][0]["clips"][0]["automation"]["opacity"]
    assert stored[0]["curve"] == EASE and "curve" not in stored[1]
    for bad in (None, [0.2, 0.1, 0.3], [1.2, 0, 0.5, 1], [0.2, 3, 0.5, 1], ["a", 0, 1, 1]):
        pts = [{"t": 0, "v": 0, "ease": "custom", **({"curve": bad} if bad is not None else {})}, {"t": SEC, "v": 1}]
        with pytest.raises(TimelineError):
            edit(doc, op="clip.automation.set", clip_id=cid, param="opacity", points=pts)


def test_ffmpeg_version_is_close_and_splitting_keeps_the_shape():
    pts = [{"t": 0, "v": 0.0, "ease": "custom", "curve": BOUNCE}, {"t": 2 * SEC, "v": 1.0, "ease": "linear"}]
    lin = automation._expand_custom(pts)
    assert len(lin) == automation.CUSTOM_STEPS + 1
    ts = np.linspace(0, 2 * SEC, 401)
    err = max(abs(automation.value_at(lin, t) - automation.value_at(pts, t)) for t in ts)
    assert err < 0.01, err  # medido: ~0,004 del recorrido con 24 tramos
    left = automation.slice_points(pts, 0, SEC)  # dividir el clip a mitad de la curva
    right = automation.slice_points(pts, SEC, 2 * SEC)
    for t in np.linspace(0, SEC, 21):
        assert automation.value_at(left, t) == pytest.approx(automation.value_at(pts, t), abs=0.01)
        assert automation.value_at(right, t) == pytest.approx(automation.value_at(pts, SEC + t), abs=0.01)


def _png(path, color: str):
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=160x120",
                    "-frames:v", "1", str(path)], check=True)  # fmt: skip
    return path


@pytest.mark.integration
def test_exported_opacity_follows_the_custom_curve(tmp_path):
    """Imagen blanca sobre negro con la opacidad de 0 a 1 según la curva: el brillo exportado sigue la fórmula."""
    doc, ids = make_doc({"w": _png(tmp_path / "blanco.png", "white")}, ["w"])
    doc, info = edit(doc, op="clip.add", media_id=ids["w"], start=0, duration=2 * SEC)
    pts = [{"t": 0, "v": 0.0, "ease": "custom", "curve": EASE}, {"t": 2 * SEC, "v": 1.0}]
    doc, _ = edit(doc, op="clip.automation.set", clip_id=info["clip_id"], param="opacity", points=pts)
    st = ExportSettings(width=160, height=120, fps=None, encoder="libx264", quality="high", fit="contain")
    report = run_export(build_plan(doc, st), tmp_path / "out", tmp_path / "tmp", "curva")
    assert report["ok"], report["problems"]
    for sec in (0.4, 0.8, 1.2, 1.6):
        got = extract_frame(report["path"], sec, 160).astype(float).mean() / 255
        want = automation.value_at(pts, int(sec * SEC))
        assert abs(got - want) < 0.03, (sec, got, want)  # brillo 0–1 frente a la curva (un fotograma y la conversión a YUV)
