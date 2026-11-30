"""Fase 12: igualar el color de un clip con el de otro (estadístico, sin modelo, con las ruedas de sombras y luces)."""

import subprocess

import numpy as np
import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.color import grade
from vedit_engine.color.analysis import match_color
from vedit_engine.color.model import validate
from vedit_engine.media import ffmpeg

H = {TOKEN_HEADER: "t"}


def _lavfi(src: str) -> np.ndarray:
    raw = subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-f", "lavfi", "-i", src, "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout  # fmt: skip
    return np.frombuffer(raw, np.uint8).reshape(240, 320, 3).astype(np.float64)


def _stats(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    px = x.reshape(-1, 3)
    return px.mean(axis=0), px.std(axis=0)


@pytest.mark.integration
def test_a_linear_cast_is_undone_exactly_and_a_real_one_mostly():
    ref = _lavfi("testsrc2=s=320x240")
    # Dominante lineal (lo que las ruedas pueden representar): rojo apagado y negros azulados.
    linear = np.clip(ref * [0.8, 1.0, 0.9] + [0, 0, 20], 0, 255)
    wheels, reach = match_color([linear], [ref], None, None)
    assert reach < 1
    out = grade(linear / 255, {"wheels": wheels}) * 255
    assert np.abs(out - ref).mean() < 1.5, np.abs(out - ref).mean()  # medido: de 12 niveles a 0,01
    # Dominante real (temperatura y exposición, que no son lineales en RGB): la media y la dispersión se acercan mucho.
    warm = grade(ref / 255, {"temperature": 35, "exposure": -0.6}) * 255
    fixed = grade(warm / 255, {"wheels": match_color([warm], [ref], None, None)[0]}) * 255
    (m0, s0), (m1, s1), (mr, sr) = _stats(warm), _stats(fixed), _stats(ref)
    assert np.abs(m1 - mr).max() < 0.2 * np.abs(m0 - mr).max(), (m0, m1, mr)
    assert np.abs(s1 - sr).max() < 0.25 * np.abs(s0 - sr).max() + 1, (s0, s1, sr)
    validate({"wheels": wheels})  # siempre dentro de lo que admiten las ruedas
    night = np.full_like(ref, 8.0)  # casi negro frente a una imagen de colores: no se alcanza, se queda en el tope
    far, reach = match_color([night], [ref], None, None)
    validate({"wheels": far})
    assert max(abs(v) for v in far["lift"] + far["gain"]) == 1 and reach > 1.25


def test_strength_scales_and_existing_color_is_measured_first():
    rng = np.random.default_rng(3)
    ref = rng.uniform(40, 220, (60, 80, 3))
    src = ref * 0.7
    full, _ = match_color([src], [ref], None, None, 1.0)
    half, _ = match_color([src], [ref], None, None, 0.5)
    assert all(h == pytest.approx(f / 2, abs=0.002) for h, f in zip(half["gain"], full["gain"], strict=True))
    assert set(full) == {"lift", "gain"}  # la gamma no se toca: no es lineal
    # Si el clip ya lleva exposición, se mide con ella: igualar dos veces lo mismo apenas cambia las ruedas.
    again, _ = match_color([src], [ref], {"wheels": full, "saturation": 0}, None)
    assert again == full
    same, _ = match_color([ref], [ref], None, None)  # igualar con uno mismo: nada que hacer
    flat = np.full((20, 20, 3), 3.0)  # imágenes planas (un fundido a negro): dispersión 0 en las dos
    flat_same, reach = match_color([flat], [flat], None, None)
    assert flat_same == {"lift": [0, 0, 0], "gain": [0, 0, 0]} and reach == 0
    assert max(abs(v) for v in same["lift"] + same["gain"]) < 0.01


def _clip_video(path, vf: str):
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "smptebars=s=320x240:r=30:d=2",
                    "-f", "lavfi", "-i", "sine=d=2", "-vf", f"format=rgb24,{vf}", "-c:v", "libx264", "-crf", "16",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)  # fmt: skip


@pytest.mark.integration
def test_api_match_is_one_undoable_step_and_brings_the_clip_to_the_reference(tmp_path):
    ref_file, tinted = tmp_path / "ref.mp4", tmp_path / "tinte.mp4"
    _clip_video(ref_file, "null")
    _clip_video(tinted, "colorchannelmixer=rr=1.0:gg=0.85:bb=0.65")
    app = create_app(Settings(token="t", data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        c.post("/api/projects", json={"name": "Igualar"}, headers=H)
        media = c.post("/api/project/media/import", json={"paths": [str(ref_file), str(tinted)]}, headers=H).json()["imported"]
        ids = [c.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": i * 2 * SEC, "duration": 2 * SEC},
                      headers=H).json()["info"]["clip_id"] for i, m in enumerate(media)]  # fmt: skip
        ref, clip = ids
        c.post("/api/project/edit", json={"op": "clip.update", "clip_ids": [clip], "params": {"color": {"saturation": 10}}},
               headers=H)  # fmt: skip
        bad = c.post("/api/color/match", json={"clip_ids": [ref], "reference_id": ref}, headers=H)
        assert bad.status_code == 400 and bad.json()["code"] == "color.bad_match"
        audio = c.post("/api/project/edit", json={"op": "track.add", "kind": "audio"}, headers=H).json()["info"]["track_id"]
        sound = c.post("/api/project/edit", json={"op": "clip.add", "media_id": media[0]["id"], "start": 0, "duration": 2 * SEC,
                       "track_id": audio}, headers=H).json()["info"]["clip_id"]  # fmt: skip  (el sonido del vídeo)
        r = c.post("/api/color/match", json={"clip_ids": [clip], "reference_id": sound}, headers=H)
        assert r.json()["code"] == "color.no_video"
        r = c.post("/api/color/match", json={"clip_ids": [clip], "reference_id": ref}, headers=H)
        assert r.status_code == 200, r.text
        assert r.json()["limited"] == []  # un tinte fuerte (azul al 65 %) se queda apenas corto: sin aviso
        color = {x["id"]: x for x in c.get("/api/project", headers=H).json()["document"]["timeline"]["tracks"][0]["clips"]}[clip]
        color = color["params"]["color"]
        assert color["saturation"] == 10 and color["wheels"] == r.json()["clips"][clip]  # lo demás se conserva
        gain = color["wheels"]["gain"]
        assert gain[2] > gain[1] > gain[0]  # devuelve el azul (y algo de verde) que quitó el tinte
        assert c.get("/api/project/history", headers=H).json()["history"][0]["label"] == "Igualar color"
        c.post("/api/project/undo", headers=H)
        after = {x["id"]: x for x in c.get("/api/project", headers=H).json()["document"]["timeline"]["tracks"][0]["clips"]}[clip]
        assert after["params"]["color"] == {"saturation": 10}
