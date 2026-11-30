"""Fase 11: modos de fusión. La exportación (FFmpeg `blend` en RGB BT.709 + `maskedmerge` con el alfa de la capa) se compara
con las fórmulas de `mix-blend-mode` de CSS (W3C Compositing), que son las que usa la vista previa."""

import subprocess

import numpy as np
import pytest
from timeline_helpers import SEC, edit, make_doc

from vedit_engine.color.analysis import extract_frame
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import TimelineError
from vedit_engine.timeline.model import BLEND_MODES

BASE = np.array([200.0, 120.0, 40.0])  # fondo (capa de abajo)
TOP = np.array([60.0, 180.0, 220.0])  # capa con el modo de fusión


def css(mode: str, cb: np.ndarray, cs: np.ndarray) -> np.ndarray:
    """Fórmulas de W3C Compositing (cb: fondo, cs: capa), en 0–255."""
    b, s = cb / 255, cs / 255

    def hard(b, s):
        return np.where(s <= 0.5, b * 2 * s, 1 - (1 - b) * (1 - (2 * s - 1)))

    out = {
        "multiply": b * s,
        "screen": b + s - b * s,
        "overlay": hard(s, b),
        "darken": np.minimum(b, s),
        "lighten": np.maximum(b, s),
        "difference": np.abs(b - s),
        "add": np.minimum(1, b + s),
        "hardlight": hard(b, s),
        "dodge": np.where(b == 0, 0, np.where(s >= 1, 1, np.minimum(1, b / np.maximum(1 - s, 1e-9)))),
        "burn": np.where(b >= 1, 1, np.where(s <= 0, 0, 1 - np.minimum(1, (1 - b) / np.maximum(s, 1e-9)))),
    }[mode]
    return out * 255


def _png(path, rgb) -> str:
    hexa = "".join(f"{int(v):02x}" for v in rgb)
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x{hexa}:s=320x240",
                    "-frames:v", "1", str(path)], check=True)  # fmt: skip
    return path


@pytest.fixture(scope="module")
def images(tmp_path_factory):
    d = tmp_path_factory.mktemp("fusion")
    return {"base": _png(d / "base.png", BASE), "top": _png(d / "top.png", TOP)}


def _export(tmp_path, images, params) -> np.ndarray:
    doc, ids = make_doc({"base": images["base"], "top": images["top"]}, ["base", "top"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["base"], start=0, duration=SEC)
    doc, _ = edit(doc, op="track.add", kind="video")
    top_track = doc["timeline"]["tracks"][0]["id"]  # la fila de arriba
    doc, info = edit(doc, op="clip.add", media_id=ids["top"], start=0, duration=SEC, track_id=top_track)
    doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params={"scale": 0.5, **params})
    st = ExportSettings(width=320, height=240, fps=None, encoder="libx264", quality="high", fit="contain")
    report = run_export(build_plan(doc, st), tmp_path / "out", tmp_path / "tmp", "fusion")
    assert report["ok"], report["problems"]
    return extract_frame(report["path"], 0.5, 320).astype(float)


def test_blend_mode_is_validated(images):
    doc, ids = make_doc({"base": images["base"]}, ["base"])
    doc, info = edit(doc, op="clip.add", media_id=ids["base"], start=0, duration=SEC)
    with pytest.raises(TimelineError):
        edit(doc, op="clip.update", clip_id=info["clip_id"], params={"blend_mode": "soft-light"})
    edit(doc, op="clip.update", clip_id=info["clip_id"], params={"blend_mode": "screen"})


@pytest.mark.integration
@pytest.mark.parametrize("mode", list(BLEND_MODES))
def test_export_matches_the_css_formula(tmp_path, images, mode):
    frame = _export(tmp_path, images, {"blend_mode": mode})
    center = frame[110:130, 150:170].reshape(-1, 3).mean(axis=0)  # dentro de la capa (la mitad central)
    corner = frame[5:25, 5:25].reshape(-1, 3).mean(axis=0)  # fuera: solo el fondo
    expected = css(mode, BASE, TOP)
    # Tolerancia 6 de 255: sin fusión el color ya llega con 2 de error (un paso por YUV 4:2:0); la fusión añade dos
    # conversiones a RGB y vuelta. Medido: 0–5. «burn» divide por la capa: con su rojo en 60, un error de 2 en la
    # entrada se multiplica por 255/60 ≈ 4,3 (medido: 7).
    tol = 10 if mode == "burn" else 6
    assert np.abs(center - expected).max() < tol, (mode, center.round(1), expected.round(1))
    assert np.abs(corner - BASE).max() < 4, (mode, corner)


@pytest.mark.integration
def test_opacity_mixes_the_blend_with_the_background(tmp_path, images):
    frame = _export(tmp_path, images, {"blend_mode": "multiply", "opacity": 0.5})
    center = frame[110:130, 150:170].reshape(-1, 3).mean(axis=0)
    expected = BASE + (css("multiply", BASE, TOP) - BASE) * 0.5
    assert np.abs(center - expected).max() < 6, (center, expected)
