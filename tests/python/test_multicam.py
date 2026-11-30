"""Fase 12: multicámara sin anidar. Tres cámaras sintéticas del mismo «salón» (cada una de un color, empezando en otro
momento) con destellos blancos en los mismos instantes reales: tras sincronizar por el sonido y cambiar de cámara, el
vídeo exportado muestra cada destello en su sitio, sea cual sea la cámara que se ve."""

import subprocess

import numpy as np
import pytest
from audio_helpers import SR, stereo, write_wav
from fastapi.testclient import TestClient
from test_audio_sync import babble, camera_version
from timeline_helpers import SEC, edit, make_doc

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.color.analysis import extract_frame
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import TimelineError

H = {TOKEN_HEADER: "t"}
FLASHES = (12.0, 16.0, 20.0)  # instantes reales (s) en los que todas las cámaras ven un destello
CAMS = {"A": ("red", 3.0, 30.0), "B": ("green", 9.5, 30.0), "C": ("blue", 0.0, 25.0)}  # color, empieza (real), dura


def _camera(tmp_path, name: str, room: np.ndarray) -> str:
    color, start, dur = CAMS[name]
    wav = write_wav(tmp_path / f"{name}.wav", stereo(camera_version(room[int(start * SR) : int((start + dur) * SR)], seed=ord(name))))
    flashes = "+".join(f"between(t,{f - start:.4f},{f - start + 0.1:.4f})" for f in FLASHES)
    out = tmp_path / f"cam_{name}.mp4"
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=160x120:r=30:d={dur}",
                    "-i", str(wav), "-vf", f"drawbox=enable='{flashes}':color=white:t=fill", "-c:v", "libx264", "-crf", "20",
                    "-g", "1", "-c:a", "aac", "-shortest", str(out)], check=True)  # fmt: skip
    return str(out)


def _kind(rgb: np.ndarray) -> str:
    r, g, b = rgb.reshape(-1, 3).mean(axis=0)
    if min(r, g, b) > 200:
        return "white"
    return {0: "red", 1: "green", 2: "blue"}[int(np.argmax([r, g, b]))]


def test_switch_angle_validates_and_keeps_sync(tmp_path):
    doc, ids = make_doc({"a": write_wav(tmp_path / "a.wav", stereo(np.zeros(SR)))}, ["a"])
    doc, info = edit(doc, op="clip.add", media_id=ids["a"], start=0)
    with pytest.raises(TimelineError):  # un audio no puede ser multicámara
        edit(doc, op="clip.multicam", clip_id=info["clip_id"], angles=[{"media_id": ids["a"], "shift": 0}])
    for bad in ({"angles": [{"media_id": "x", "shift": 0}], "angle": 0}, {"angles": [{"media_id": "x", "shift": 1.5}] * 2, "angle": 0},
                {"angles": [{"media_id": "x", "shift": 0}] * 2, "angle": 2}):  # fmt: skip
        with pytest.raises(TimelineError):
            edit(doc, op="clip.update", clip_id=info["clip_id"], params={"multicam": bad})


@pytest.mark.integration
def test_multicam_syncs_switches_and_exports_in_sync(tmp_path):
    room = babble(45, seed=21)
    files = {n: _camera(tmp_path, n, room) for n in CAMS}
    app = create_app(Settings(token="t", data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        c.post("/api/projects", json={"name": "Multicámara"}, headers=H)
        imported = c.post("/api/project/media/import", json={"paths": list(files.values())}, headers=H).json()["imported"]
        mid = {n: next(m["id"] for m in imported if m["path"].endswith(f"cam_{n}.mp4")) for n in CAMS}
        cid = c.post("/api/project/edit", json={"op": "clip.add", "media_id": mid["A"], "start": 0}, headers=H).json()["info"]["clip_id"]
        r = c.post("/api/multicam", json={"clip_id": cid, "media_ids": [mid["B"], mid["C"]]}, headers=H)
        assert r.status_code == 200, r.text
        # B empezó 6,5 s después que A; C, 3 s antes.
        offsets = {a["media_id"]: a["offset_s"] for a in r.json()["angles"]}
        assert abs(offsets[mid["B"]] - 6.5) < 0.001 and abs(offsets[mid["C"]] + 3.0) < 0.001, offsets
        assert r.json()["audio_detached"]
        assert c.get("/api/project/history", headers=H).json()["history"][0]["label"] == "Crear multicámara (3 cámaras)"

        def switch(t, angle, clip=None):
            doc = c.get("/api/project", headers=H).json()["document"]
            video = next(t_ for t_ in doc["timeline"]["tracks"] if t_["kind"] == "video")["clips"]
            under = clip or next(x["id"] for x in video if x["timeline_start"] <= t * SEC < x["timeline_start"] + x["duration"])
            return c.post("/api/project/edit", json={"op": "clip.switch_angle", "clip_id": under, "angle": angle, "time": int(t * SEC)}, headers=H)

        early = switch(3, 1)  # B empieza en el segundo 6,5 del montaje
        assert early.status_code == 400 and early.json()["code"] == "timeline.angle_gap"
        assert switch(10, 1).status_code == 200  # [10, 30) → B
        assert switch(15, 2).status_code == 200  # C acaba en el 22: [15, 22) → C y [22, 30) sigue en B
        assert switch(22, 1).status_code == 400  # ya es B: nada que cambiar
        assert switch(25, 0).status_code == 200  # [25, 30) → A
        doc = c.get("/api/project", headers=H).json()["document"]
        tracks = {t["kind"]: t["clips"] for t in doc["timeline"]["tracks"]}
        program = [(x["timeline_start"] / SEC, x["params"]["multicam"]["angle"]) for x in tracks["video"]]
        assert program == [(0, 0), (10, 1), (15, 2), (22, 1), (25, 0)], program  # los intentos fallidos no dejan cortes
        assert len(tracks["audio"]) == 1 and tracks["audio"][0]["duration"] == 30 * SEC  # el sonido sigue entero
        c.post("/api/project/undo", headers=H)  # deshacer el último cambio quita su corte
        undone = c.get("/api/project", headers=H).json()["document"]
        assert len(next(t for t in undone["timeline"]["tracks"] if t["kind"] == "video")["clips"]) == 4
        c.post("/api/project/redo", headers=H)

    st = ExportSettings(width=160, height=120, fps=None, encoder="libx264", quality="low", fit="contain")
    report = run_export(build_plan(doc, st), tmp_path / "out", tmp_path / "tmp", "multicam")
    assert report["ok"], report["problems"]
    path = report["path"]
    seen = {t: _kind(extract_frame(path, t, 64)) for t in (5.0, 12.5, 18.5, 23.5, 27.0)}
    assert seen == {5.0: "red", 12.5: "green", 18.5: "blue", 23.5: "green", 27.0: "red"}, seen
    # Destellos reales 12, 16 y 20 → montaje 9 (cámara A), 13 (B) y 17 (C): cada cámara en sincronía.
    for t in (9.0, 13.0, 17.0):
        assert _kind(extract_frame(path, t + 0.05, 64)) == "white", t  # el destello dura 3 fotogramas
        assert _kind(extract_frame(path, t - 0.1, 64)) != "white", t
