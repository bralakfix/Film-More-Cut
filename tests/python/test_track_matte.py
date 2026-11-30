"""Fase 11: máscara de pista (track matte). Un clip rojo sobre un fondo azul se recorta con lo que hay en la pista de
encima: por su alfa o por su luminosidad, invertida o no. La máscara no se dibuja y se respeta la opacidad del clip."""

import subprocess

import numpy as np
import pytest
from timeline_helpers import SEC, edit, make_doc

from vedit_engine.color.analysis import extract_frame
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import TimelineError

RED, BLUE = np.array([220.0, 30.0, 30.0]), np.array([30.0, 30.0, 220.0])


def _png(path, vf: str) -> str:
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black@0.0:s=320x240,format=rgba",
                    "-vf", vf, "-frames:v", "1", str(path)], check=True)  # fmt: skip
    return path


@pytest.fixture(scope="module")
def images(tmp_path_factory):
    d = tmp_path_factory.mktemp("matte")
    return {
        "blue": _png(d / "azul.png", "drawbox=c=0x1e1edc@1:t=fill:replace=1"),
        "red": _png(d / "rojo.png", "drawbox=c=0xdc1e1e@1:t=fill:replace=1"),
        # Alfa: un cuadrado blanco en el centro, el resto transparente.
        "alpha": _png(d / "alfa.png", "drawbox=x=80:y=60:w=160:h=120:c=white@1:t=fill:replace=1"),
        # Luminosidad: opaco; franja izquierda blanca, central gris medio, derecha negra.
        "luma": _png(d / "luma.png", "drawbox=c=black@1:t=fill:replace=1,drawbox=x=0:y=0:w=106:h=240:c=white@1:t=fill:replace=1,"
                                     "drawbox=x=106:y=0:w=108:h=240:c=0x808080@1:t=fill:replace=1"),
    }  # fmt: skip


def _export(tmp_path, images, matte_image: str | None, matte: dict, content: dict | None = None):
    names = {"blue": images["blue"], "red": images["red"]}
    if matte_image:
        names["m"] = images[matte_image]
    doc, ids = make_doc(names, list(names))
    doc, _ = edit(doc, op="clip.add", media_id=ids["blue"], start=0, duration=SEC)
    doc, _ = edit(doc, op="track.add", kind="video")
    doc, info = edit(doc, op="clip.add", media_id=ids["red"], start=0, duration=SEC, track_id=doc["timeline"]["tracks"][0]["id"])
    doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params={"track_matte": matte, **(content or {})})
    if matte_image:
        doc, _ = edit(doc, op="track.add", kind="video")
        doc, _ = edit(doc, op="clip.add", media_id=ids["m"], start=0, duration=SEC, track_id=doc["timeline"]["tracks"][0]["id"])
    st = ExportSettings(width=320, height=240, fps=None, encoder="libx264", quality="high", fit="contain")
    plan = build_plan(doc, st)
    report = run_export(plan, tmp_path / "out", tmp_path / "tmp", "matte")
    assert report["ok"], report["problems"]
    return extract_frame(report["path"], 0.5, 320).astype(float), plan.summary["warnings"]


def _at(frame, y, x):
    return frame[y - 5 : y + 5, x - 5 : x + 5].reshape(-1, 3).mean(axis=0)


def _close(a, b, tol=8):
    return np.abs(a - b).max() < tol


@pytest.mark.integration
def test_alpha_matte_shows_the_clip_only_where_the_matte_is_and_hides_the_matte(tmp_path, images):
    frame, _ = _export(tmp_path, images, "alpha", {"mode": "alpha"})
    assert _close(_at(frame, 120, 160), RED), _at(frame, 120, 160)  # dentro del cuadrado: el clip (no el blanco de la máscara)
    assert _close(_at(frame, 20, 20), BLUE), _at(frame, 20, 20)  # fuera: el fondo
    inverted, _ = _export(tmp_path, images, "alpha", {"mode": "alpha", "invert": True})
    assert _close(_at(inverted, 120, 160), BLUE) and _close(_at(inverted, 20, 20), RED)


@pytest.mark.integration
def test_luma_matte_follows_the_brightness(tmp_path, images):
    frame, _ = _export(tmp_path, images, "luma", {"mode": "luma"})
    assert _close(_at(frame, 120, 50), RED), _at(frame, 120, 50)  # blanco: entero
    assert _close(_at(frame, 120, 270), BLUE), _at(frame, 120, 270)  # negro: nada
    half = _at(frame, 120, 160)  # gris medio: a medias
    assert _close(half, (RED + BLUE) / 2, 14), half


@pytest.mark.integration
def test_the_clip_keeps_its_own_opacity_and_without_a_matte_it_is_hidden(tmp_path, images):
    frame, _ = _export(tmp_path, images, "alpha", {"mode": "alpha"}, {"opacity": 0.5})
    assert _close(_at(frame, 120, 160), (RED + BLUE) / 2, 10), _at(frame, 120, 160)
    alone, warnings = _export(tmp_path, images, None, {"mode": "alpha"})
    assert _close(_at(alone, 120, 160), BLUE) and any("máscara" in w for w in warnings)


def test_track_matte_is_validated(images):
    doc, ids = make_doc({"red": images["red"]}, ["red"])
    doc, info = edit(doc, op="clip.add", media_id=ids["red"], start=0, duration=SEC)
    for bad in ({"mode": "shape"}, {"mode": "alpha", "invert": "sí"}, {"mode": "luma", "otra": 1}, "alpha"):
        with pytest.raises(TimelineError):
            edit(doc, op="clip.update", clip_id=info["clip_id"], params={"track_matte": bad})
