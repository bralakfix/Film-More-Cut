"""Fase 10 · estabilizar, detectar escenas, reproducción inversa y marcadores (con vídeos sintéticos de resultado conocido)."""

import subprocess
import time
from fractions import Fraction

import numpy as np
import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC, beep_times, edit, flash_times, make_doc, stream_info

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg, tools
from vedit_engine.render import ExportSettings, build_plan, run_export

TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}
FRAME = SEC // 30


def _ff(*args):
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", *map(str, args)], check=True)


def _frames(path, w=160, h=120) -> np.ndarray:
    raw = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-i", str(path), "-an", "-vf", f"scale={w}:{h},format=gray",
         "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, h, w).astype(np.float64)


def _shift(a: np.ndarray, b: np.ndarray) -> float:
    """Desplazamiento (px) entre dos fotogramas por correlación de fase."""
    fa, fb = np.fft.fft2(a - a.mean()), np.fft.fft2(b - b.mean())
    r = fa * np.conj(fb)
    corr = np.abs(np.fft.ifft2(r / (np.abs(r) + 1e-9)))
    y, x = np.unravel_index(np.argmax(corr), corr.shape)
    y = y - a.shape[0] if y > a.shape[0] // 2 else y
    x = x - a.shape[1] if x > a.shape[1] // 2 else x
    return float(np.hypot(x, y))


def _shake(path) -> float:
    """Movimiento medio entre fotogramas seguidos, en la zona central (sin bordes)."""
    f = _frames(path, 320, 240)[:, 60:180, 80:240]
    return float(np.mean([_shift(f[i], f[i + 1]) for i in range(len(f) - 1)]))


@pytest.fixture(scope="module")
def shaky(tmp_path_factory):
    """Plano fijo con temblor de cámara conocido (desplazamientos de hasta ±20 px) y un tono."""
    d = tmp_path_factory.mktemp("shaky")
    still = d / "still.png"
    _ff("-f", "lavfi", "-i", "testsrc2=s=480x360:r=30", "-frames:v", "1", still)
    out = d / "temblor.mp4"
    jitter = "crop=320:240:x='80+14*sin(n*1.7)+6*sin(n*3.1)':y='60+12*sin(n*2.3)+5*sin(n*4.1)'"
    _ff("-loop", "1", "-framerate", "30", "-i", still, "-f", "lavfi", "-i", "sine=f=440:sample_rate=48000",
        "-t", "4", "-vf", jitter, "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", out)  # fmt: skip
    return out


@pytest.fixture(scope="module")
def scenes(tmp_path_factory):
    """Tres planos distintos con cortes exactos en 2,0 s y 3,5 s."""
    out = tmp_path_factory.mktemp("scenes") / "escenas.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=2", "-f", "lavfi", "-i", "smptebars=s=320x240:r=30:d=1.5",
        "-f", "lavfi", "-i", "mandelbrot=s=320x240:r=30", "-filter_complex",
        "[2:v]trim=duration=1.5,format=yuv420p[m];[0:v]format=yuv420p[a];[1:v]format=yuv420p[b];[a][b][m]concat=n=3:v=1:a=0",
        "-c:v", "libx264", "-crf", "18", out)  # fmt: skip
    return out


@pytest.fixture(scope="module")
def ramp(tmp_path_factory):
    """Cada fotograma un poco más claro que el anterior (3 s): el orden de los fotogramas se lee en su brillo."""
    out = tmp_path_factory.mktemp("ramp") / "rampa.mp4"
    _ff("-f", "lavfi", "-i", "nullsrc=s=160x120:r=30,geq=lum='20+N*2':cb=128:cr=128", "-f", "lavfi",
        "-i", "sine=f=440:sample_rate=48000", "-t", "3", "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p",
        "-c:a", "aac", out)  # fmt: skip
    return out


def _settings():
    return ExportSettings(320, 240, None, "libx264", "high", "contain")


# ---- Estabilización ---------------------------------------------------------------------------------


@pytest.mark.integration
def test_stabilization_removes_most_of_the_camera_shake(shaky, tmp_path):
    trf = tmp_path / "analisis.trf"
    tools.stabilize_detect(shaky, 0, 4 * SEC, trf)
    assert trf.stat().st_size > 0
    media = {"sync": shaky}
    doc, ids = make_doc(media, ["sync"])
    doc, info = edit(doc, op="clip.add", media_id=ids["sync"], start=0, duration=3 * SEC, source_in=SEC // 2)
    plain = run_export(build_plan(doc, _settings()), tmp_path / "a", tmp_path / "t", "sin")
    clip_id = info["clip_id"]
    doc, _ = edit(doc, op="clip.stabilize", clip_id=clip_id, file=str(trf), **{"from": 0}, to=4 * SEC, smoothing=15)
    report = run_export(build_plan(doc, _settings()), tmp_path / "b", tmp_path / "t", "con")
    assert plain["ok"] and report["ok"], report["problems"]
    assert report["duration_s"] == pytest.approx(3.0, abs=0.05) and report["audio"]["codec"] == "aac"
    before, after = _shake(plain["path"]), _shake(report["path"])
    assert before > 8 and after < before * 0.35, (before, after)


def test_a_stabilized_clip_must_stay_inside_the_analysed_part(media_files):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, info = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=2 * SEC, duration=2 * SEC, source_in=SEC)
    cid = info["clip_id"]
    with pytest.raises(VeditError):
        edit(doc, op="clip.stabilize", clip_id=cid, file="D:/x.trf", **{"from": SEC}, to=3 * SEC, smoothing=500)
    doc, _ = edit(doc, op="clip.stabilize", clip_id=cid, file="D:/x.trf", **{"from": SEC}, to=3 * SEC)
    assert doc["timeline"]["tracks"][0]["clips"][0]["params"]["stabilize"]["smoothing"] == 15
    with pytest.raises(VeditError) as exc:  # alargarlo hacia la izquierda sale de lo analizado
        edit(doc, op="clip.trim", clip_id=cid, edge="start", time=SEC + SEC // 2)
    assert exc.value.code.endswith("stabilize_range")
    doc, _ = edit(doc, op="clip.trim", clip_id=cid, edge="end", time=3 * SEC)  # acortarlo sí se puede
    doc, _ = edit(doc, op="clip.stabilize", clip_id=cid, smoothing=40)
    assert doc["timeline"]["tracks"][0]["clips"][0]["params"]["stabilize"]["smoothing"] == 40
    doc, _ = edit(doc, op="clip.stabilize", clip_id=cid, remove=True)
    assert "stabilize" not in doc["timeline"]["tracks"][0]["clips"][0]["params"]


# ---- Escenas ----------------------------------------------------------------------------------------


@pytest.mark.integration
def test_scene_cuts_are_found_within_one_frame(scenes):
    cuts = tools.detect_scenes(scenes, 0, 5 * SEC)
    assert [round(c["time"] / SEC, 3) for c in cuts] == pytest.approx([2.0, 3.5], abs=1 / 30 + 1e-6)
    later = tools.detect_scenes(scenes, SEC, 4 * SEC)  # solo una parte del medio: los tiempos siguen siendo del medio
    assert [round(c["time"] / SEC, 3) for c in later] == pytest.approx([2.0, 3.5], abs=1 / 30 + 1e-6)


def test_split_at_many_times_keeps_the_material_contiguous(media_files):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, info = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=6 * SEC, source_in=SEC)
    doc, info = edit(doc, op="clip.split_at", clip_id=info["clip_id"], times=[4 * SEC, 2 * SEC, 9 * SEC, 2 * SEC])
    clips = doc["timeline"]["tracks"][0]["clips"]
    assert [(c["timeline_start"], c["duration"], c["source_in"]) for c in clips] == [
        (0, 2 * SEC, SEC), (2 * SEC, 2 * SEC, 3 * SEC), (4 * SEC, 2 * SEC, 5 * SEC),
    ]  # fmt: skip
    assert len(info["clip_ids"]) == 2


# ---- Reproducción inversa ---------------------------------------------------------------------------


@pytest.mark.integration
def test_reverse_in_chunks_plays_every_frame_backwards(ramp, tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "REVERSE_MEMORY", int(160 * 120 * 1.5 * 21))  # trozos de 0,7 s: varios trozos
    assert tools.reverse_chunk_seconds(160, 120, 30) == pytest.approx(0.7)
    out = tmp_path / "inverso.mp4"
    tools.reverse_media(ramp, 0, 3 * SEC, out, tmp_path / "w", width=160, height=120, fps=Fraction(30), has_audio=True)
    original, reversed_ = _frames(ramp).mean(axis=(1, 2)), _frames(out).mean(axis=(1, 2))
    assert len(reversed_) == len(original) == 90
    assert np.abs(reversed_ - original[::-1]).max() < 2.5  # cada fotograma en su sitio, al revés
    assert list((tmp_path / "w").iterdir()) == []  # los trozos temporales se borran
    info = stream_info(out)
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}
    assert float(info["format"]["duration"]) == pytest.approx(3.0, abs=0.05)


@pytest.mark.integration
def test_reverse_ignores_subtitle_tracks_of_the_source(ramp, tmp_path, monkeypatch):
    """Un medio con pista de subtítulos (p. ej. un .ts con teletexto o ARIB) se invierte igual: las partes se generan con
    `-sn` y el resultado solo lleva imagen y sonido, al revés y sincronizados."""
    srt = tmp_path / "s.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,500\nHola\n", encoding="utf-8")
    source = tmp_path / "con-subtitulos.mkv"
    _ff("-i", ramp, "-i", srt, "-map", "0", "-map", "1", "-c", "copy", "-c:s", "ass", source)
    assert "subtitle" in {s["codec_type"] for s in stream_info(source)["streams"]}
    calls: list[list] = []
    real = ffmpeg.run_with_progress

    def spy(args, *a, **kw):
        calls.append([str(x) for x in args])
        return real(args, *a, **kw)

    monkeypatch.setattr(ffmpeg, "run_with_progress", spy)
    out = tmp_path / "inverso.mp4"
    tools.reverse_media(source, 0, 3 * SEC, out, tmp_path / "w", width=160, height=120, fps=Fraction(30), has_audio=True)
    parts = [c for c in calls if "reverse" in " ".join(c) and "-vf" in c]
    assert parts and all("-sn" in c for c in parts)
    others = [c for c in calls if c not in parts]
    assert others and all("-sn" not in c for c in others)  # el cambio se limita a las partes de imagen
    info = stream_info(out)
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}
    assert float(info["format"]["duration"]) == pytest.approx(3.0, abs=0.05)
    original, reversed_ = _frames(ramp).mean(axis=(1, 2)), _frames(out).mean(axis=(1, 2))
    assert len(reversed_) == 90 and np.abs(reversed_ - original[::-1]).max() < 2.5


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def _wait(client, job_type, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        jobs = [j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["type"] == job_type]
        if jobs and jobs[0]["status"] in ("done", "failed", "cancelled"):
            assert jobs[0]["status"] == "done", jobs[0]
            return jobs[0]
        time.sleep(0.2)
    raise TimeoutError(job_type)


def _project(client, path, seconds=3):
    client.post("/api/projects", json={"name": "Herramientas"}, headers=H)
    (m,) = client.post("/api/project/media/import", json={"paths": [str(path)]}, headers=H).json()["imported"]
    r = client.post(
        "/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0, "duration": seconds * SEC}, headers=H
    )
    return m, r.json()["info"]["clip_id"]


def _doc(client):
    return client.get("/api/project", headers=H).json()["document"]


@pytest.mark.integration
def test_reverse_through_the_api_keeps_sound_with_picture_and_toggles_back(client, media_files, tmp_path):
    media, clip_id = _project(client, media_files["sync.mp4"])
    r = client.post(f"/api/project/clips/{clip_id}/reverse", headers=H)
    assert r.status_code == 200, r.text
    _wait(client, "media.reverse")
    doc = _doc(client)
    clip = doc["timeline"]["tracks"][0]["clips"][0]
    rev = next(m for m in doc["media"] if m.get("reversed_from") == media["id"])
    assert clip["media_id"] == rev["id"] and rev["reversed_range"] == {"from": 0, "to": 5 * SEC}
    assert clip["source_in"] == 2 * SEC  # [0, 3) del original ↔ [5 − 3, 5 − 0) del invertido
    report = run_export(build_plan(doc, ExportSettings(320, 240, None, "libx264", "low", "contain")),
                        tmp_path / "x", tmp_path / "t", "inverso")  # fmt: skip
    assert report["ok"], report["problems"]
    flashes, beeps = flash_times(report["path"], 30.0), beep_times(report["path"])
    # Al revés, el destello (0,1 s) empieza en 2,9 − k y el pitido (0,05 s) en 2,95 − k: van 0,05 s por detrás.
    assert flashes == pytest.approx([0.9, 1.9, 2.9], abs=1 / 30 + 0.01)
    assert beeps == pytest.approx([0.95, 1.95, 2.95], abs=0.02)
    # Otra vez: vuelve al original al momento, y deshacer vuelve al invertido.
    r = client.post(f"/api/project/clips/{clip_id}/reverse", headers=H).json()
    assert r["applied"]
    clip = _doc(client)["timeline"]["tracks"][0]["clips"][0]
    assert clip["media_id"] == media["id"] and clip["source_in"] == 0
    client.post("/api/project/undo", headers=H)
    assert _doc(client)["timeline"]["tracks"][0]["clips"][0]["media_id"] == rev["id"]
    # El original no se puede quitar mientras su invertido esté en uso.
    r = client.delete(f"/api/project/media/{media['id']}", headers=H)
    assert r.json()["code"] == "media.in_use"


@pytest.mark.integration
def test_stabilize_and_scenes_through_the_api(client, shaky, scenes):
    _media, clip_id = _project(client, shaky)
    assert client.post(f"/api/project/clips/{clip_id}/stabilize", json={"smoothing": 20}, headers=H).status_code == 200
    _wait(client, "media.stabilize")
    stab = _doc(client)["timeline"]["tracks"][0]["clips"][0]["params"]["stabilize"]
    assert stab["smoothing"] == 20 and stab["from"] == 0 and stab["to"] == 4 * SEC
    history = client.get("/api/project/history", headers=H).json()["history"]
    assert history[0]["label"] == "Estabilizar"

    media, clip_id = _project(client, scenes, seconds=5)
    client.post(f"/api/project/clips/{clip_id}/scenes", json={"threshold": 10}, headers=H)
    job = _wait(client, "media.scenes")
    result = job["result"]
    assert [c["time"] for c in result["cuts"]] == pytest.approx([2 * SEC, 3.5 * SEC], abs=FRAME)
    assert len(result["scenes"]) == 3 and result["scenes"][0]["start"] == 0
    r = client.post("/api/project/edit", json={"op": "clip.split_at", "clip_id": clip_id,
                                                "times": [c["time"] for c in result["cuts"]]}, headers=H)  # fmt: skip
    assert r.status_code == 200 and len(_doc(client)["timeline"]["tracks"][0]["clips"]) == 3
    r = client.post("/api/project/edit", json={"op": "media.section.add_many", "media_id": media["id"],
                                                "origin": "scene", "sections": result["scenes"]}, headers=H)  # fmt: skip
    assert r.status_code == 200, r.text
    sections = next(m for m in _doc(client)["media"] if m["id"] == media["id"])["sections"]
    assert [s["origin"] for s in sections] == ["scene"] * 3


# ---- Marcadores -------------------------------------------------------------------------------------


def test_markers_add_edit_delete_and_undo(media_files):
    doc, _ = make_doc(media_files, [])
    doc, info = edit(doc, op="marker.add", time=SEC + 7, name="  Toma buena ", color="green")
    (m,) = doc["timeline"]["markers"]
    assert m == {"id": info["marker_id"], "time": SEC, "name": "Toma buena", "color": "green"}  # ajustado a fotograma
    doc, info2 = edit(doc, op="marker.add", time=0)
    assert [x["id"] for x in doc["timeline"]["markers"]] == [info2["marker_id"], info["marker_id"]]  # ordenados
    doc, _ = edit(doc, op="marker.update", marker_id=info["marker_id"], comment="Usar en el tráiler", name="")
    assert doc["timeline"]["markers"][1] == {"id": info["marker_id"], "time": SEC, "color": "green",
                                             "comment": "Usar en el tráiler"}  # fmt: skip
    for bad in ({"color": "pink"}, {"name": "x" * 201}):
        with pytest.raises(VeditError):
            edit(doc, op="marker.update", marker_id=info["marker_id"], **bad)
    with pytest.raises(VeditError):
        edit(doc, op="marker.delete", marker_id="nope")
    doc, _ = edit(doc, op="marker.delete", marker_id=info["marker_id"])
    assert len(doc["timeline"]["markers"]) == 1
    doc, _ = edit(doc, op="marker.delete", all=True)
    assert doc["timeline"]["markers"] == []


def test_versions_keep_their_markers(media_files):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    doc, _ = edit(doc, op="marker.add", time=SEC, name="A")
    doc, info = edit(doc, op="version.save", name="Con marcador")
    doc, _ = edit(doc, op="marker.delete", all=True)
    doc, _ = edit(doc, op="version.restore", version_id=info["version_id"])
    assert [m["name"] for m in doc["timeline"]["markers"]] == ["A"]
