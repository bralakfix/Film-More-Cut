"""Fase 2 por la API: edición reversible, exportación con verificación, reproducción del resultado y comentarios."""

import time

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC, flash_times, stream_start

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

pytestmark = pytest.mark.integration
H = {TOKEN_HEADER: "t"}


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token="t", data_dir=tmp_path), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def wait_jobs(client, timeout=120, types=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        jobs = [j for j in client.get("/api/jobs", headers=H).json()["jobs"] if not types or j["type"] in types]
        if jobs and all(j["status"] in ("done", "failed", "cancelled") for j in jobs):
            return jobs
        time.sleep(0.2)
    raise TimeoutError


def edit(client, **body):
    r = client.post("/api/project/edit", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def project(client, media_files):
    client.post("/api/projects", json={"name": "Fase 2"}, headers=H)
    r = client.post(
        "/api/project/media/import",
        headers=H,
        json={"paths": [str(media_files["sync.mp4"]), str(media_files["tone.wav"])]},
    )
    media = {m["path"].split("\\")[-1]: m["id"] for m in r.json()["imported"]}
    wait_jobs(client)
    return media


def timeline(client):
    return client.get("/api/project", headers=H).json()["document"]["timeline"]["tracks"]


def test_edit_undo_redo_and_errors_via_api(client, project):
    sync = project["sync.mp4"]
    added = edit(client, op="clip.add", media_id=sync, start=0, duration=6 * SEC)
    clip, track = added["info"]["clip_id"], added["info"]["track_id"]
    assert added["label"].startswith("Añadir") and added["can_undo"]

    edit(client, op="clip.split", clip_id=clip, time=2 * SEC)
    edit(client, op="clip.trim", clip_id=clip, edge="end", time=SEC)
    clips = timeline(client)[0]["clips"]
    assert [(c["timeline_start"], c["duration"]) for c in clips] == [(0, SEC), (2 * SEC, 4 * SEC)]

    bad = client.post(
        "/api/project/edit", json={"op": "clip.move", "clip_id": clips[1]["id"], "start": SEC // 2}, headers=H
    )
    assert bad.status_code == 400 and bad.json()["code"] == "timeline.overlap"
    assert client.post("/api/project/edit", json={"op": "nope"}, headers=H).json()["code"] == "timeline.unknown_op"
    assert client.post("/api/project/edit", json={}, headers=H).json()["code"] == "timeline.unknown_op"

    history = client.get("/api/project/history", headers=H).json()["history"]
    assert [h["label"] for h in history][:2] == ["Recortar final", "Dividir clip"]
    for _ in range(3):
        client.post("/api/project/undo", headers=H)
    assert timeline(client) == []
    client.post("/api/project/redo", headers=H)
    assert len(timeline(client)[0]["clips"]) == 1

    # Un medio usado en la línea de tiempo no se puede quitar
    r = client.delete(f"/api/project/media/{sync}", headers=H)
    assert r.status_code == 400 and r.json()["code"] == "media.in_use"
    assert track == timeline(client)[0]["id"]


def test_export_flow_verify_listing_and_playback(client, project, media_files):
    sync = project["sync.mp4"]
    added = edit(client, op="clip.add", media_id=sync, start=0, duration=3 * SEC)
    edit(client, op="clip.add", media_id=project["tone.wav"], start=SEC)

    options = client.get("/api/export/options", headers=H).json()
    assert {p["id"] for p in options["profiles"]} >= {"youtube-1080p", "review-540p"}
    assert len(options["encoders"]) == 4

    job = client.post(
        "/api/project/export", headers=H, json={"profile_id": "review-540p", "name": "Mi video: prueba"}
    ).json()
    assert job["type"] == "render.export" and job["resources"] == {"cpu_heavy": 2}
    done = wait_jobs(client, types={"render.export"})[0]
    assert done["status"] == "done", done["error"]
    report = done["result"]
    assert report["ok"] and report["video"]["width"] == 960 and report["audio"]["sample_rate"] == 48000
    assert report["path"].endswith("Mi video_ prueba.mp4")

    listing = client.get("/api/project/exports", headers=H).json()["exports"]
    assert [e["job_id"] for e in listing] == [done["id"]]
    ranged = client.get(f"/api/exports/{done['id']}/stream", headers={**H, "Range": "bytes=0-199"})
    assert ranged.status_code == 206 and len(ranged.content) == 200 and ranged.headers["content-type"] == "video/mp4"
    assert flash_times(report["path"], 30, stream_start(report["path"], "video"))[:3] == [0.0, 1.0, 2.0]

    assert client.get("/api/exports/nope/stream", headers=H).status_code == 404
    assert client.get(f"/api/exports/{done['id']}/stream").status_code == 401
    assert added["info"]["track_id"]


def test_export_validations_return_clear_errors(client, project):
    r = client.post("/api/project/export", json={"profile_id": "review-540p"}, headers=H)
    assert r.status_code == 400 and r.json()["code"] == "render.empty"
    edit(client, op="clip.add", media_id=project["sync.mp4"], start=0, duration=SEC)
    assert (
        client.post("/api/project/export", json={"profile_id": "no-existe"}, headers=H).json()["code"]
        == "export.unknown_profile"
    )
    r = client.post("/api/project/export", json={"profile_id": "review-540p", "encoder": "h264_nvenc"}, headers=H)
    assert r.json()["code"] == "export.encoder_unavailable"  # el registro de capacidades de la prueba está vacío
    r = client.post("/api/project/export", json={"profile_id": "review-540p", "quality": "ultra"}, headers=H)
    assert r.json()["code"] == "export.bad_quality"


def test_cancel_export_through_queue(client, project, media_files, tmp_path):
    client.post("/api/project/media/import", headers=H, json={"paths": [str(media_files["long_720p.mp4"])]})
    wait_jobs(client)
    long_id = next(
        m["id"]
        for m in client.get("/api/project/media", headers=H).json()["media"]
        if m["path"].endswith("long_720p.mp4")
    )
    edit(client, op="clip.add", media_id=long_id, start=0)
    job = client.post("/api/project/export", json={"profile_id": "uhd-2160p", "quality": "high"}, headers=H).json()
    deadline = time.monotonic() + 30
    while client.get("/api/jobs", headers=H).json()["jobs"][0]["progress"] < 0.01 and time.monotonic() < deadline:
        time.sleep(0.05)
    client.post(f"/api/jobs/{job['id']}/cancel", headers=H)
    final = next(j for j in wait_jobs(client) if j["id"] == job["id"])
    assert final["status"] == "cancelled"
    assert not list((tmp_path / "exports").glob("*")), "cancelar no deja archivos"
    assert client.get("/api/project/exports", headers=H).json()["exports"] == []


def test_comments_lifecycle_and_anchoring(client, project):
    sync = project["sync.mp4"]
    added = edit(client, op="clip.add", media_id=sync, start=0, duration=8 * SEC)
    clip = added["info"]["clip_id"]

    created = client.post(
        "/api/project/comments", headers=H, json={"text": "  Baja la música aquí  ", "type": "audio", "time": 5 * SEC}
    ).json()
    c = next(x for x in created["comments"] if x["id"] == created["comment_id"])
    assert c["text"] == "Baja la música aquí" and c["status"] == "pending" and c["time"] == 5 * SEC
    assert c["project_version"] >= 1 and not c["orphaned"]

    assert (
        client.post("/api/project/comments", headers=H, json={"text": "  ", "time": 0}).json()["code"]
        == "timeline.comment_empty"
    )
    assert (
        client.post("/api/project/comments", headers=H, json={"text": "x", "type": "otro", "time": 0}).status_code
        == 400
    )

    # Mover el clip no cambia el contenido señalado: el comentario sigue al origen (5 s de origen → 7 s)
    edit(client, op="clip.move", clip_id=clip, start=2 * SEC)
    moved = client.get("/api/project/comments", headers=H).json()["comments"][0]
    assert moved["time"] == 7 * SEC and not moved["orphaned"]

    # Se elimina la sección 4–6 s del origen: el comentario queda huérfano en su última posición conocida
    edit(client, op="clip.split", time=6 * SEC)  # 6 s de línea de tiempo = 4 s de origen
    clips = timeline(client)[0]["clips"]
    edit(client, op="clip.split", clip_ids=[clips[1]["id"]], time=8 * SEC)  # = 6 s de origen
    middle = timeline(client)[0]["clips"][1]["id"]
    edit(client, op="clip.delete", clip_ids=[middle], ripple=True)
    orphan = client.get("/api/project/comments", headers=H).json()["comments"][0]
    assert orphan["orphaned"] and orphan["time"] == 5 * SEC
    client.post("/api/project/undo", headers=H)
    client.post("/api/project/undo", headers=H)
    client.post("/api/project/undo", headers=H)
    assert not client.get("/api/project/comments", headers=H).json()["comments"][0]["orphaned"]

    upd = client.patch(
        f"/api/project/comments/{c['id']}", headers=H, json={"status": "processed", "result": "Se bajó la música 6 dB"}
    ).json()["comments"][0]
    assert (upd["status"], upd["result"]) == ("processed", "Se bajó la música 6 dB")
    assert client.patch(f"/api/project/comments/{c['id']}", headers=H, json={"status": "hecho"}).status_code == 400
    assert client.patch("/api/project/comments/nope", headers=H, json={"status": "accepted"}).status_code == 400

    # Todo persiste al cerrar y reabrir
    path = client.get("/api/project", headers=H).json()["path"]
    client.post("/api/projects/close", headers=H)
    client.post("/api/projects/open", json={"path": path}, headers=H)
    again = client.get("/api/project/comments", headers=H).json()["comments"]
    assert [(x["text"], x["status"]) for x in again] == [("Baja la música aquí", "processed")]
    assert client.delete(f"/api/project/comments/{c['id']}", headers=H).json()["comments"] == []


def test_a_comment_can_be_edited_and_moved_and_keeps_following_the_content(client, project):
    clip = edit(client, op="clip.add", media_id=project["sync.mp4"], start=0, duration=8 * SEC)["info"]["clip_id"]
    cid = client.post(
        "/api/project/comments", headers=H, json={"text": "Corta aquí", "type": "cut", "time": 1 * SEC}
    ).json()["comment_id"]

    # Mover el comentario (la franja de comentarios lo arrastra): se reancla al contenido de su nuevo instante.
    moved = client.patch(f"/api/project/comments/{cid}", headers=H, json={"time": 3 * SEC, "text": "Corta justo aquí"})
    c = moved.json()["comments"][0]
    assert (c["time"], c["text"], c["anchor"]["source_time"]) == (3 * SEC, "Corta justo aquí", 3 * SEC)
    assert c["anchor"]["clip_id"] == clip and not c["orphaned"]

    # El nuevo anclaje sigue al contenido: el clip se desplaza 2 s y el comentario con él (3 s de origen → 5 s).
    edit(client, op="clip.move", clip_id=clip, start=2 * SEC)
    assert client.get("/api/project/comments", headers=H).json()["comments"][0]["time"] == 5 * SEC

    # Mover y editar es un paso deshacible: deshacer el movimiento del clip y luego el del comentario lo devuelve.
    client.post("/api/project/undo", headers=H)
    client.post("/api/project/undo", headers=H)
    back = client.get("/api/project/comments", headers=H).json()["comments"][0]
    assert (back["time"], back["text"]) == (1 * SEC, "Corta aquí")

    # Fuera del montaje queda sin ancla (en su posición) y los instantes inválidos se rechazan.
    far = client.patch(f"/api/project/comments/{cid}", headers=H, json={"time": 20 * SEC}).json()["comments"][0]
    assert far["time"] == 20 * SEC and far["anchor"] is None
    assert client.patch(f"/api/project/comments/{cid}", headers=H, json={"time": -1}).status_code == 400
    assert client.patch(f"/api/project/comments/{cid}", headers=H, json={"time": 20 * SEC}).status_code == 400


def test_a_comment_can_point_at_a_stretch_and_follows_the_content(client, project):
    """Informe del usuario: un comentario de un punto ocupaba en la franja mucho más que el fallo que señalaba (su texto) y
    no dejaba comentar justo después. Ahora puede señalar un tramo («de 20,9 s a 22,1 s») con su duración real."""
    clip = edit(client, op="clip.add", media_id=project["sync.mp4"], start=0, duration=8 * SEC)["info"]["clip_id"]
    r = client.post(
        "/api/project/comments", headers=H, json={"text": "Mal etiquetado", "time": 1 * SEC, "duration": 2 * SEC}
    )
    cid = r.json()["comment_id"]
    c = next(x for x in r.json()["comments"] if x["id"] == cid)
    assert (c["time"], c["end"], c["duration"]) == (1 * SEC, 3 * SEC, 2 * SEC)
    # Otro comentario justo después del tramo.
    client.post("/api/project/comments", headers=H, json={"text": "Otro fallo", "time": 3 * SEC})
    ends = [(x["time"], x["end"]) for x in client.get("/api/project/comments", headers=H).json()["comments"]]
    assert ends == [(1 * SEC, 3 * SEC), (3 * SEC, 3 * SEC)]  # un punto: fin = inicio
    # El tramo sigue al contenido y se puede cambiar o quitar (con deshacer).
    edit(client, op="clip.move", clip_id=clip, start=2 * SEC)
    c = client.get("/api/project/comments", headers=H).json()["comments"][0]
    assert (c["time"], c["end"]) == (3 * SEC, 5 * SEC)
    c = client.patch(f"/api/project/comments/{cid}", headers=H, json={"duration": SEC}).json()["comments"][0]
    assert c["end"] - c["time"] == SEC
    c = client.patch(f"/api/project/comments/{cid}", headers=H, json={"duration": 0}).json()["comments"][0]
    assert "duration" not in c and c["end"] == c["time"]
    client.post("/api/project/undo", headers=H)
    assert client.get("/api/project/comments", headers=H).json()["comments"][0]["duration"] == SEC
    bad = client.post("/api/project/comments", headers=H, json={"text": "x", "time": 0, "duration": -5})
    assert bad.status_code == 400


def test_timeline_survives_close_and_reopen(client, project):
    edit(client, op="clip.add", media_id=project["sync.mp4"], start=0, duration=4 * SEC)
    edit(client, op="clip.add", media_id=project["tone.wav"], start=SEC)
    edit(client, op="track.update", track_id=timeline(client)[1]["id"], name="Voz principal", volume_db=-6)
    doc = client.get("/api/project", headers=H).json()
    client.post("/api/projects/close", headers=H)
    reopened = client.post("/api/projects/open", json={"path": doc["path"]}, headers=H).json()
    assert reopened["document"] == doc["document"]
    assert [t["name"] for t in reopened["document"]["timeline"]["tracks"]] == ["Video 1", "Voz principal"]
