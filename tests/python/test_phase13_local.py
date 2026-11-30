"""Fase 13 sin modelos nuevos: reducir el ruido del vídeo (FFmpeg), pixelar las caras que se mueven (YuNet, ya instalado) y
traducir los subtítulos (Qwen3-8B, ya instalado). Todo con archivos reales."""

import subprocess
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_phase9b_faces import MODEL, encode, needs_model, scene_moving, x_of
from test_phase10b import _export_with, _gray_frames
from timeline_helpers import SEC, edit, make_doc

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg
from vedit_engine.mosaic import mosaic_from_faces
from vedit_engine.mosaic import validate as validate_mosaic
from vedit_engine.plugins import PluginCatalog
from vedit_engine.render import ExportSettings, build_plan

pytestmark = pytest.mark.integration


# ---- Reducir ruido ------------------------------------------------------------------------------------------------------


def test_denoise_is_in_the_catalog_and_only_shows_on_export():
    plugin = PluginCatalog.load().get("builtin.effect.denoise", "effect")
    assert plugin.manifest["entry"]["preview"] == "none"


def test_denoise_removes_noise_that_changes_every_frame_and_keeps_the_picture(media_files, tmp_path):
    """Una imagen fija con ruido distinto en cada fotograma (como un vídeo con poca luz): el efecto reduce mucho la
    variación entre fotogramas y deja la imagen media casi igual (no la convierte en una mancha)."""
    noisy = tmp_path / "ruido.mp4"
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-loop", "1", "-i", str(media_files["frame.png"]),
                    "-t", "2", "-r", "30", "-vf", "scale=320:240,format=yuv420p,noise=alls=12:allf=t", "-c:v", "libx264", "-crf", "8",
                    "-pix_fmt", "yuv420p", str(noisy)], check=True)  # fmt: skip
    before = _gray_frames(_export_with(media_files, tmp_path, noisy, None, name="original"), 320, 240)
    after = _gray_frames(_export_with(media_files, tmp_path, noisy, [{"plugin": "builtin.effect.denoise", "params": {}}],
                                      name="limpio"), 320, 240)  # fmt: skip
    flicker = lambda f: np.abs(np.diff(f[5:], axis=0)).mean()  # noqa: E731  (cambio entre fotogramas: es ruido)
    assert flicker(after) < 0.5 * flicker(before), (flicker(before), flicker(after))  # medido a mano: −63 % con 8/12
    assert np.abs(after[5:].mean(axis=0) - before[5:].mean(axis=0)).mean() < 4  # la imagen media no cambia


# ---- Mosaico de caras (YuNet, ya instalado) ------------------------------------------------------------------------------

H_ = {TOKEN_HEADER: "t"}
ROOT = MODEL.parents[3]


def _faces_data(samples, fps=5):
    return {"fps": {"num": fps, "den": 1}, "people": [{"index": 0, "samples": samples}]}


def test_mosaic_boxes_follow_the_face_in_media_time_and_split_on_long_gaps():
    face = [0.3, 0.4, 0.1, 0.13]
    data = _faces_data([face] * 10 + [None] * 10 + [[0.7, 0.4, 0.1, 0.13]] * 10)  # 2 s, 2 s sin cara, 2 s
    clip = {"source_in": 5 * SEC, "speed": {"num": 2, "den": 1}}
    value = mosaic_from_faces(data, clip)
    assert len(value["boxes"]) == 2  # el hueco de 2 s corta el tramo: no se pixela lo que hay entre medias
    first, second = value["boxes"]
    assert first["points"][0][0] == 5 * SEC  # tiempo del medio: source_in + muestra × velocidad
    assert second["points"][0][0] == 5 * SEC + 2 * 4 * SEC  # la muestra 20 (4 s del clip) a 2× = 8 s del medio
    assert first["points"] == [[5 * SEC, 0.3, 0.4], first["points"][-1]]  # quieta: se queda en dos puntos
    assert abs(first["w"] - 0.15) < 1e-6 and abs(first["h"] - 0.195) < 1e-6  # cara × 1,5
    validate_mosaic(value)
    for bad in ({"blocks": 8, "face_h": 0.1}, {**value, "blocks": 1}, {**value, "boxes": [{"w": 0.1, "h": 0.1, "points": []}]},
                {**value, "boxes": [{"w": 0.1, "h": 0.1, "points": [[10, 0.5, 0.5], [5, 0.5, 0.5]]}]}):  # fmt: skip
        with pytest.raises(VeditError):
            validate_mosaic(bad)
    with pytest.raises(VeditError):
        mosaic_from_faces(data, clip, people=[3])


def test_a_clip_with_a_mosaic_cannot_have_a_transition(media_files):
    """En el tramo de la transición la imagen se compone sin el mosaico: se verían las caras."""
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, a = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    doc, b = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=2 * SEC, source_in=SEC, duration=2 * SEC)
    doc, _ = edit(doc, op="transition.set", clip_id=b["clip_id"], plugin="builtin.transition.crossfade", duration=SEC // 2)
    doc, _ = edit(doc, op="clip.update", clip_ids=[b["clip_id"]], params={"face_mosaic": {
        "blocks": 8, "face_h": 0.2, "boxes": [{"w": 0.3, "h": 0.3, "points": [[SEC, 0.5, 0.5]]}]}})  # fmt: skip
    with pytest.raises(VeditError) as exc:
        build_plan(doc, ExportSettings(320, 240, None, "libx264", "low", "contain"))
    assert exc.value.code == "render.transition_conflict"


def _detail(path, t, cx, cy, half):
    """Detalle (diferencia media entre píxeles vecinos) de un cuadrado centrado en (cx, cy), en fracciones del cuadro."""
    raw = subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-ss", f"{t}", "-i", str(path), "-frames:v", "1",
                          "-vf", "format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout  # fmt: skip
    w, h = 960, 540
    img = np.frombuffer(raw, np.uint8).reshape(h, w).astype(float)
    x, y, r = int(cx * w), int(cy * h), int(half * h)
    sub = img[max(0, y - r) : y + r, max(0, x - r) : x + r]
    return float(np.abs(np.diff(sub, axis=1)).mean() + np.abs(np.diff(sub, axis=0)).mean())


def _wait(client, job_id, timeout=240):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in client.get("/api/jobs?all=true", headers=H_).json()["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.3)
    raise TimeoutError(job_id)


@needs_model
def test_the_mosaic_pixelates_the_moving_face_in_the_export_and_survives_a_split(tmp_path):
    """Una cara dibujada que va de izquierda a derecha: YuNet la encuentra, se aplica el mosaico desde la API y en el
    archivo exportado la cara pierde el detalle en cada instante; el fondo lejos de la cara no cambia. Después se divide
    el clip y la cara sigue pixelada (las cajas van en tiempo del medio)."""
    video = encode(tmp_path / "cara.mp4", scene_moving, 6)
    app = create_app(Settings(token="t", data_dir=tmp_path / "data", models_dir=ROOT / "models"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        c.post("/api/projects", json={"name": "Mosaico"}, headers=H_)
        (m,) = c.post("/api/project/media/import", json={"paths": [str(video)]}, headers=H_).json()["imported"]
        clip_id = c.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0}, headers=H_).json()["info"]["clip_id"]

        def export(name):
            job = c.post("/api/project/export", json={"profile_id": "review-540p", "name": name}, headers=H_).json()
            done = _wait(c, job["id"])
            assert done["status"] == "done" and done["result"]["ok"], done.get("error")
            return done["result"]["path"]

        plain = export("sin mosaico")
        job = c.post("/api/vision/faces", json={"clip_id": clip_id}, headers=H_).json()
        found = _wait(c, job["id"])
        assert found["status"] == "done", found.get("error")
        r = c.post(f"/api/vision/faces/{found['result']['faces_id']}/mosaic", json={}, headers=H_)
        assert r.status_code == 200, r.text
        assert r.json()["label"] == "Cambiar mosaico de caras" or "mosaico" in r.json()["label"]
        mosaic = export("con mosaico")
        for t in (0.6, 1.8, 3.3, 4.6):
            cx = float(x_of(t))
            before, after = _detail(plain, t, cx, 0.45, 0.06), _detail(mosaic, t, cx, 0.45, 0.06)
            assert after < 0.5 * before, (t, before, after)
            far = 0.1 if cx > 0.5 else 0.9  # lejos de la cara, la imagen no cambia
            assert abs(_detail(mosaic, t, far, 0.85, 0.05) - _detail(plain, t, far, 0.85, 0.05)) < 0.5

        c.post("/api/project/edit", json={"op": "clip.split", "clip_ids": [clip_id], "time": 3 * SEC}, headers=H_)
        split = export("dividido")
        cx = float(x_of(4.6))
        assert _detail(split, 4.6, cx, 0.45, 0.06) < 0.5 * _detail(plain, 4.6, cx, 0.45, 0.06)
