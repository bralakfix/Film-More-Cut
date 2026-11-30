"""Exportación E1: un tramo del montaje (entrada/salida o los clips seleccionados), carpeta de destino, resolución y fps
propios, y tamaño estimado antes de exportar. Todo con archivos reales codificados y medidos con ffprobe."""

import json
import shutil
import subprocess
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_phase7_feedback import caption_set
from test_phase8_segments import gray_frames
from timeline_helpers import SEC, beep_times, edit, flash_times, make_doc, stream_info

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_backend.workspace import Workspace
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine.captions import project_cues
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.render.estimate import bitrate_estimate, sample_estimate
from vedit_engine.render.excerpt import build_excerpt_plan, check_range, excerpt_cues, excerpt_document

FRAME = SEC // 30
SMALL = {"id": "t", "width": 320, "height": 240, "encoder": "libx264", "quality": "high", "fit": "contain"}


def _settings(**kw) -> ExportSettings:
    return ExportSettings.from_profile(SMALL, **kw)


@pytest.fixture
def two_clips(media_files):
    """Pista de abajo: A = sync.mp4 en [0, 7 s) y B = sync.mp4 desde 1 s en [7, 13 s), con fundido cruzado de 1 s en el
    corte. Pista de arriba: C = sync.mp4 reducido en [3, 11 s), con fundido de entrada de 1 s y posición animada.
    sync.mp4 tiene un destello y un pitido al empezar cada segundo."""
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=7 * SEC)
    doc, b = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=7 * SEC, source_in=SEC, duration=6 * SEC)
    doc, _ = edit(doc, op="transition.set", clip_id=b["clip_id"], plugin="builtin.transition.crossfade", duration=SEC)
    doc, _ = edit(doc, op="track.add", kind="video")
    top = doc["timeline"]["tracks"][0]["id"]
    doc, c = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=3 * SEC, duration=8 * SEC, track_id=top)
    doc, _ = edit(doc, op="clip.update", clip_ids=[c["clip_id"]], params={"fade_in": SEC, "scale": 0.4})
    doc, _ = edit(doc, op="clip.automation.set", clip_id=c["clip_id"], param="x",
                  points=[{"t": 0, "v": -0.3}, {"t": 8 * SEC, "v": 0.3}])  # fmt: skip
    return doc


# ---- Tramo: el mismo resultado que la exportación completa ---------------------------------------------------------


@pytest.mark.integration
def test_a_range_is_the_full_export_cut_at_its_edges(two_clips, tmp_path):
    """Cada tramo da los mismos fotogramas que la exportación completa en ese intervalo: desde el principio, quitando el
    principio de un clip, atravesando la transición y hasta el final (con el clip anterior ya innecesario)."""
    st = _settings()
    full = run_export(build_plan(two_clips, st), tmp_path / "full", tmp_path / "t", "completo")
    assert full["ok"], full["problems"]
    whole = gray_frames(full["path"])
    for a, b in [(0, 2), (4.5, 6.5), (6.5, 9.0), (10.2, 13.0)]:
        start, end = check_range(two_clips, round(a * 30) * FRAME, round(b * 30) * FRAME)
        report = run_export(build_excerpt_plan(two_clips, st, start, end), tmp_path / "r", tmp_path / "t", f"tramo {a}")
        assert report["ok"], (a, report["problems"])
        assert report["duration_s"] == pytest.approx(b - a, abs=1 / 30 + 0.025), a
        part = gray_frames(report["path"])
        expected = whole[round(a * 30) : round(b * 30)]
        assert part.shape == expected.shape, (a, part.shape, expected.shape)
        diff = np.abs(part - expected).mean(axis=1).max()
        assert diff <= 3, (a, diff)  # dos codificaciones del mismo contenido: solo difieren en el ruido de compresión
    window, origin = excerpt_document(two_clips, 306 * FRAME, 13 * SEC)  # 10,2 s
    top, bottom = window["timeline"]["tracks"]
    (clip,) = bottom["clips"]  # A ya no hace falta: B pierde el principio y su transición
    assert origin == 246 * FRAME and "transition" not in clip and clip["timeline_start"] == 0
    (overlay,) = top["clips"]  # C también pierde el principio; su animación sigue en el mismo sitio del montaje
    assert overlay["timeline_start"] == 0 and overlay["automation"]["x"][0]["t"] == 0


@pytest.mark.integration
def test_image_and_sound_stay_in_sync_at_the_edges_of_a_range(media_files, tmp_path):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=8 * SEC)
    start, end = check_range(doc, int(2.5 * SEC), int(6.5 * SEC))
    plan = build_excerpt_plan(doc, _settings(), start, end)
    report = run_export(plan, tmp_path / "x", tmp_path / "t", "sincronia")
    assert report["ok"], report["problems"]
    assert report["duration_s"] == pytest.approx(4.0, abs=1 / 30 + 0.025)
    flashes, beeps = flash_times(report["path"], 30), beep_times(report["path"])
    assert flashes == pytest.approx([0.5, 1.5, 2.5, 3.5], abs=1 / 30 + 1e-6)
    assert beeps == pytest.approx([0.5, 1.5, 2.5, 3.5], abs=0.005)
    assert max(abs(f - b) for f, b in zip(flashes, beeps, strict=True)) <= 1 / 30


@pytest.mark.integration
def test_a_range_keeps_its_own_chapters_and_subtitles(media_files, tmp_path):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=8 * SEC)
    for t, name in ((1, "Uno"), (3, "Tres"), (5, "Cinco")):
        doc, _ = edit(doc, op="marker.add", time=t * SEC, name=name)
    report = run_export(build_excerpt_plan(doc, _settings(chapters=True), 2 * SEC, 6 * SEC), tmp_path / "x",
                        tmp_path / "t", "capitulos")  # fmt: skip
    assert report["ok"], report["problems"]
    out = subprocess.run([str(ffmpeg.find_ffmpeg().ffprobe), "-v", "error", "-show_chapters", "-of", "json",
                          report["path"]], capture_output=True, text=True, encoding="utf-8", check=True).stdout  # fmt: skip
    chapters = [(round(float(c["start_time"]), 2), c["tags"]["title"]) for c in json.loads(out)["chapters"]]
    assert chapters == [(0, "Inicio"), (1, "Tres"), (3, "Cinco")]
    with pytest.raises(VeditError) as exc:  # sin marcadores dentro del tramo
        build_excerpt_plan(doc, _settings(chapters=True), int(5.5 * SEC), 7 * SEC)
    assert exc.value.code == "render.no_chapters" and "tramo" in exc.value.user_message
    # Subtítulos: los del tramo, desplazados a su entrada y recortados a sus bordes.
    doc, _ = edit(doc, op="captions.set", set=caption_set(ids["sync.mp4"], [(1.5, "una frase que cruza la entrada")]))
    cues = excerpt_cues(doc, 2 * SEC, 6 * SEC)
    (whole,) = project_cues(doc)
    assert len(cues) == 1 and cues[0]["start"] == 0 and cues[0]["end"] == whole["end"] - 2 * SEC
    assert all(0 <= w["start"] <= w["end"] <= 4 * SEC for w in cues[0]["words"])
    assert excerpt_cues(doc, 6 * SEC, 8 * SEC) == []


def test_ranges_outside_the_montage_or_shorter_than_a_frame_are_refused(media_files):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=4 * SEC)
    for start, end in ((5 * SEC, 6 * SEC), (-SEC, SEC), (SEC, SEC), (SEC, SEC + FRAME // 3)):
        with pytest.raises(VeditError) as exc:
            check_range(doc, start, end)
        assert exc.value.code == "export.bad_range"
    assert check_range(doc, SEC + 5, 9 * SEC) == (SEC, 4 * SEC)  # a la rejilla de fotogramas y al final del montaje


# ---- Resolución y fps propios -------------------------------------------------------------------------------------------


@pytest.mark.integration
def test_custom_size_and_fps_reach_the_file(media_files, tmp_path):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=3 * SEC)
    st = _settings(width=640, height=360, fps={"num": 25, "den": 1})
    report = run_export(build_plan(doc, st), tmp_path / "x", tmp_path / "t", "propio")
    assert report["ok"], report["problems"]
    video = next(s for s in stream_info(report["path"])["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"], video["avg_frame_rate"]) == (640, 360, "25/1")
    ntsc = _settings(fps={"num": 30000, "den": 1001})
    assert ntsc.fps == pytest.approx(29.97, abs=0.001)


@pytest.mark.parametrize(
    "overrides,code",
    [
        ({"width": 641}, "export.bad_size"),
        ({"height": 14}, "export.bad_size"),
        ({"width": 8192}, "export.bad_size"),
        ({"width": 4352, "height": 2448, "encoder": "h264_nvenc"}, "export.bad_size"),
        ({"fps": {"num": 0, "den": 1}}, "export.bad_fps"),
        ({"fps": {"num": 121, "den": 1}}, "export.bad_fps"),
        ({"fps": {"num": 30, "den": 0}}, "export.bad_fps"),
    ],
)
def test_impossible_sizes_and_frame_rates_are_refused(overrides, code):
    with pytest.raises(VeditError) as exc:
        _settings(**overrides)
    assert exc.value.code == code
    _settings(width=4352, height=2448, encoder="hevc_nvenc")  # H.265 por NVENC sí llega


# ---- Carpeta de destino --------------------------------------------------------------------------------------------------


def test_invalid_destination_folders_are_refused(tmp_path):
    (tmp_path / "archivo.txt").write_text("x", encoding="utf-8")
    for folder, code in (("relativa\\carpeta", "export.bad_folder"), (str(tmp_path / "no-existe"), "export.bad_folder"),
                         (str(tmp_path / "archivo.txt"), "export.bad_folder")):  # fmt: skip
        with pytest.raises(VeditError) as exc:
            Workspace.export_folder(folder)
        assert exc.value.code == code, folder
    assert Workspace.export_folder(str(tmp_path)) == tmp_path
    assert sorted(p.name for p in tmp_path.iterdir()) == ["archivo.txt"]  # la prueba de escritura no deja rastro


@pytest.mark.skipif(shutil.which("icacls") is None, reason="icacls no está disponible")
def test_a_folder_without_write_permission_is_refused(tmp_path):
    """Permiso real de Windows: se niega la escritura a «Todos» en una carpeta de prueba y se restaura al terminar."""
    locked = tmp_path / "solo-lectura"
    locked.mkdir()
    subprocess.run(["icacls", str(locked), "/deny", "*S-1-1-0:(W,AD)"], check=True, capture_output=True)
    try:
        with pytest.raises(VeditError) as exc:
            Workspace.export_folder(str(locked))
        assert exc.value.code == "export.folder_readonly"
    finally:
        subprocess.run(["icacls", str(locked), "/remove:d", "*S-1-1-0"], check=True, capture_output=True)
    assert Workspace.export_folder(str(locked)) == locked


# ---- Estimación del tamaño ------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def busy_video(tmp_path_factory):
    """12 s de imagen con mucho detalle y ruido que cambia (lo difícil de comprimir) y un tono: el tamaño depende del
    contenido, como en un vídeo real."""
    out = tmp_path_factory.mktemp("estimacion") / "ruido.mp4"
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30,noise=alls=25:allf=t",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "12",
                    "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2", str(out)],
                   check=True, capture_output=True, timeout=180)  # fmt: skip
    return out


@pytest.mark.integration
def test_the_size_estimate_brackets_the_real_file(busy_video, tmp_path):
    files = {"ruido.mp4": busy_video}
    doc, ids = make_doc(files, ["ruido.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["ruido.mp4"], start=0, duration=12 * SEC)
    cases = [
        _settings(width=640, height=360, quality="medium"),  # calidad constante: muestras
        _settings(width=640, height=360, bitrate_kbps=3000),  # tasa fija: cuenta
        _settings(container="wav"),  # PCM: exacto
        _settings(container="flac"),  # sin pérdida comprimido: muestras
    ]
    for st in cases:
        plan = build_plan(doc, st)
        estimate = bitrate_estimate(plan) or sample_estimate(doc, st, 0, 12 * SEC, tmp_path / "t")
        real = run_export(plan, tmp_path / "x", tmp_path / "t", st.container)["size_bytes"]
        assert estimate["low"] <= real <= estimate["high"], (st.container, st.bitrate_kbps, estimate, real)
        assert abs(estimate["bytes"] - real) / real <= 0.2, (st.container, st.bitrate_kbps, estimate["bytes"], real)
        if st.container == "wav":
            assert estimate["method"] == "bitrate" and abs(estimate["bytes"] - real) / real < 0.001
    assert not list((tmp_path / "t").glob("estimacion-*"))  # las muestras se borran


# ---- A través de la API ----------------------------------------------------------------------------------------------------

TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def _wait(client, job_id, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.25)
    raise TimeoutError(job_id)


@pytest.mark.integration
def test_api_exports_a_range_to_a_chosen_folder_and_estimates_first(client, media_files, tmp_path):
    client.post("/api/projects", json={"name": "E1"}, headers=H)
    (m,) = client.post("/api/project/media/import", json={"paths": [str(media_files["sync.mp4"])]}, headers=H).json()["imported"]
    for start in (0, 4):  # dos clips: «los seleccionados» son el segundo, de 4 s a 8 s
        client.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": start * SEC,
                                               "duration": 4 * SEC}, headers=H)  # fmt: skip
    folder = tmp_path / "Mis vídeos"
    folder.mkdir()
    body = {"profile_id": "review-540p", "name": "tramo", "range": {"start": 4 * SEC, "end": 8 * SEC},
            "folder": str(folder), "width": 480, "height": 270, "fps": {"num": 24, "den": 1}}  # fmt: skip
    bad = client.post("/api/project/export", json={**body, "folder": str(tmp_path / "no-existe")}, headers=H)
    assert bad.status_code == 400 and bad.json()["code"] == "export.bad_folder"
    bad = client.post("/api/project/export", json={**body, "range": {"start": 9 * SEC, "end": 10 * SEC}}, headers=H)
    assert bad.json()["code"] == "export.bad_range"
    assert not [j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["type"] == "render.export"]

    est = client.post("/api/project/export/estimate", json=body, headers=H).json()
    assert est["method"] is None and est["duration_s"] == pytest.approx(4.0)  # calidad constante: hay que medir
    est = client.post("/api/project/export/estimate", json={**body, "samples": True}, headers=H).json()
    measured = _wait(client, est["job"]["id"])
    assert measured["status"] == "done", measured["error"]
    assert measured["result"]["method"] == "samples" and measured["result"]["bytes"] > 0

    job = client.post("/api/project/export", json=body, headers=H).json()
    done = _wait(client, job["id"])
    assert done["status"] == "done", done["error"]
    result = done["result"]
    assert result["ok"] and result["range"] == [4 * SEC, 8 * SEC]
    assert result["path"].startswith(str(folder)) and result["duration_s"] == pytest.approx(4.0, abs=0.06)
    assert (result["video"]["width"], result["video"]["height"], result["video"]["fps"]) == (480, 270, "24/1")
    stream = client.get(f"/api/exports/{job['id']}/stream", headers=H)
    assert stream.status_code == 200 and len(stream.content) == result["size_bytes"]
    low, high = measured["result"]["low"], measured["result"]["high"]
    assert low <= result["size_bytes"] <= high, (low, result["size_bytes"], high)
