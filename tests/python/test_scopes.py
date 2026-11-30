"""Fase 12: monitores de color (histograma, forma de onda y vectorscopio) sobre el fotograma tal como se exporta."""

import numpy as np
import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.color.scopes import VECTOR_SIZE, WAVE_COLUMNS, WAVE_LEVELS, scopes, vector_target

H = {TOKEN_HEADER: "t"}


def _img(*colors, h=40, w=120):
    """Franjas verticales de los colores dados (RGB 0–255), de izquierda a derecha."""
    img = np.zeros((h, w, 3), np.uint8)
    for i, c in enumerate(colors):
        img[:, i * w // len(colors) : (i + 1) * w // len(colors)] = c
    return img


def test_black_and_white_are_counted_as_clipped_and_land_at_the_ends():
    s = scopes(_img((0, 0, 0), (255, 255, 255)))
    assert s["clipped_black"] == pytest.approx(50) and s["clipped_white"] == pytest.approx(50)
    y = s["histogram"]["y"]
    assert y[0] == 1.0 and y[255] == 1.0 and sum(y[1:255]) == 0
    wave = np.array(s["waveform"]["data"])
    n = s["waveform"]["columns"]
    assert wave.shape == (WAVE_LEVELS, n) and n == 120  # imagen de 120 px: una columna por píxel, sin huecos
    assert wave[0, : n // 2].min() > 0 and wave[-1, n // 2 :].min() > 0  # negro abajo a la izquierda, blanco arriba a la derecha
    assert wave[-1, : n // 2].max() == 0  # y nada blanco en esa mitad
    assert scopes(_img((0, 0, 0), w=480))["waveform"]["columns"] == WAVE_COLUMNS
    vec = np.array(s["vectorscope"]["data"])
    assert vec.shape == (VECTOR_SIZE, VECTOR_SIZE) and vec[VECTOR_SIZE // 2, VECTOR_SIZE // 2] == 1.0  # grises: centro


def test_colors_land_where_the_vectorscope_marks_say():
    for rgb in ((191, 0, 0), (0, 191, 0), (0, 0, 191), (191, 191, 0)):
        vec = np.array(scopes(_img(rgb))["vectorscope"]["data"])
        row, col = np.unravel_index(vec.argmax(), vec.shape)
        tx, ty = vector_target(tuple(v / 255 for v in rgb))
        assert abs(col / (VECTOR_SIZE - 1) - tx) < 0.03 and abs(row / (VECTOR_SIZE - 1) - ty) < 0.03, rgb
    rx, ry = vector_target((0.75, 0, 0))
    bx, by = vector_target((0, 0, 0.75))
    assert ry < 0.5 < by and bx > 0.5 > rx  # rojo arriba a la izquierda, azul abajo a la derecha (como en un monitor real)


@pytest.mark.integration
def test_api_scopes_measure_the_exported_frame(tmp_path, media_files):
    """El fotograma lleva el color del clip: con la exposición al mínimo, la forma de onda se va abajo."""
    app = create_app(Settings(token="t", data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        c.post("/api/projects", json={"name": "Monitores"}, headers=H)
        (m,) = c.post("/api/project/media/import", json={"paths": [str(media_files["frame.png"])]}, headers=H).json()["imported"]
        clip = c.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0, "duration": 2 * SEC},
                      headers=H).json()["info"]["clip_id"]  # fmt: skip
        plain = c.post("/api/color/scopes", json={"time": SEC // 2}, headers=H)
        assert plain.status_code == 200, plain.text
        data = plain.json()
        assert set(data["targets"]) == {"R", "Mg", "B", "Cy", "G", "Yl"} and data["size"][0] == 480
        c.post("/api/project/edit", json={"op": "clip.update", "clip_ids": [clip], "params": {"color": {"exposure": -3}}},
               headers=H)  # fmt: skip
        dark = c.post("/api/color/scopes", json={"time": SEC // 2}, headers=H).json()
        mean_level = lambda d: np.average(np.arange(256), weights=np.array(d["histogram"]["y"]) + 1e-12)  # noqa: E731
        assert mean_level(dark) < 0.5 * mean_level(data), (mean_level(data), mean_level(dark))
        assert not list((tmp_path / "data" / "temp").glob("monitores-*"))  # el fotograma temporal se borra
