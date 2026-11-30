"""Flujo completo de la Fase 1 a través de la API: proyecto → importar → derivados → reproducir → reabrir."""

import time

import pytest
from conftest import sha256_file
from fastapi.testclient import TestClient

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

pytestmark = pytest.mark.integration
TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}


@pytest.fixture
def client(tmp_path):
    # Registro vacío: sin NVENC, los proxies se generan con libx264 (resultado determinista).
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def _wait_jobs(client, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        jobs = client.get("/api/jobs", headers=H).json()["jobs"]
        if jobs and all(j["status"] in ("done", "failed", "cancelled") for j in jobs):
            return jobs
        time.sleep(0.2)
    raise TimeoutError(jobs)


def test_full_phase1_flow(client, media_files, tmp_path):
    originals = {n: sha256_file(media_files[n]) for n in ("clip_h264.mp4", "clip_mkv.mkv", "tone.wav", "frame.png")}

    assert client.get("/api/project", headers=H).status_code == 409  # sin proyecto
    state = client.post("/api/projects", json={"name": "Prueba Fase 1"}, headers=H).json()
    assert state["document"]["name"] == "Prueba Fase 1" and state["version"] == 0

    paths = [str(media_files[n]) for n in originals] + [
        str(media_files["corrupt.mp4"]),
        "relativa/video.mp4",
        str(media_files["clip_h264.mp4"]),
    ]
    result = client.post("/api/project/media/import", json={"paths": paths}, headers=H).json()
    assert len(result["imported"]) == 4
    assert {e["code"] for e in result["errors"]} == {"media.unreadable", "media.relative_path"}
    assert len(result["skipped"]) == 1  # duplicado

    jobs = _wait_jobs(client)
    assert all(j["status"] == "done" for j in jobs), [j["error"] for j in jobs]
    # mp4: miniaturas + onda; mkv: miniaturas + onda + proxy; wav: onda; png: miniatura
    assert sorted(j["type"] for j in jobs).count("media.proxy") == 1
    assert len(jobs) == 7

    listing = {m["path"].split("\\")[-1]: m for m in client.get("/api/project/media", headers=H).json()["media"]}
    assert all(m["playable"] and m["online"] for m in listing.values())
    assert all(d["state"] == "ready" for m in listing.values() for d in m["derived"].values())

    mkv = listing["clip_mkv.mkv"]
    r = client.get(f"/api/media/{mkv['id']}/stream?token={TOKEN}", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100 and r.headers["content-type"] == "video/mp4"

    mp4 = listing["clip_h264.mp4"]
    full = client.get(f"/api/media/{mp4['id']}/stream", headers=H)
    assert full.status_code == 200 and full.content == media_files["clip_h264.mp4"].read_bytes()

    assert client.get(f"/api/media/{mp4['id']}/thumbs", headers=H).headers["content-type"] == "image/jpeg"
    assert len(client.get(f"/api/media/{listing['tone.wav']['id']}/waveform", headers=H).json()["peaks"]) > 90
    assert client.get(f"/api/media/{mp4['id']}/stream").status_code == 401  # sin token

    # Undo / redo de la importación
    doc_before = client.get("/api/project", headers=H).json()["document"]
    client.delete(f"/api/project/media/{mp4['id']}", headers=H)
    assert len(client.get("/api/project", headers=H).json()["document"]["media"]) == 3
    undone = client.post("/api/project/undo", headers=H).json()
    assert undone["document"] == doc_before and undone["can_redo"]

    # Cerrar y reabrir: mismo documento, derivados reutilizados de la caché
    path = undone["path"]
    client.post("/api/projects/close", headers=H)
    reopened = client.post("/api/projects/open", json={"path": path}, headers=H).json()
    assert reopened["document"] == doc_before
    recent = client.get("/api/projects", headers=H).json()["recent"]
    assert recent[0]["path"] == path and recent[0]["exists"]
    assert all(m["playable"] for m in client.get("/api/project/media", headers=H).json()["media"])
    assert list((tmp_path / "backups").rglob("*.vedit")), "abrir crea una copia de seguridad"

    for name, digest in originals.items():
        assert sha256_file(media_files[name]) == digest, f"{name} fue modificado"


def test_events_websocket_reports_job_progress(client, media_files):
    client.post("/api/projects", json={"name": "WS"}, headers=H)
    with client.websocket_connect(f"/api/events?token={TOKEN}") as ws:
        assert ws.receive_json()["type"] == "hello"
        client.post("/api/project/media/import", json={"paths": [str(media_files["tone.wav"])]}, headers=H)
        seen = []
        while not any(e.get("type") == "job" and e["job"]["status"] == "done" for e in seen):
            seen.append(ws.receive_json())
    assert any(e["type"] == "project" for e in seen)


def test_events_websocket_requires_token(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/api/events") as ws:
        ws.receive_json()


def test_cancel_proxy_job(client, media_files, tmp_path):
    long_clip = tmp_path / "long.mkv"
    import subprocess

    from vedit_engine.media.ffmpeg import find_ffmpeg

    subprocess.run(
        [
            str(find_ffmpeg().ffmpeg),
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(media_files["long_720p.mp4"]),
            "-c",
            "copy",
            str(long_clip),
        ],
        check=True,
    )
    client.post("/api/projects", json={"name": "Cancelar"}, headers=H)
    client.post("/api/project/media/import", json={"paths": [str(long_clip)]}, headers=H)
    proxy = next(j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["type"] == "media.proxy")
    deadline = time.monotonic() + 30
    while client.get("/api/jobs", headers=H).json()["jobs"][0]["status"] == "queued" and time.monotonic() < deadline:
        time.sleep(0.05)
    client.post(f"/api/jobs/{proxy['id']}/cancel", headers=H)
    jobs = _wait_jobs(client)
    assert next(j for j in jobs if j["id"] == proxy["id"])["status"] == "cancelled"
    media = client.get("/api/project/media", headers=H).json()["media"][0]
    assert media["derived"]["proxy"]["state"] == "cancelled" and not media["playable"]
    assert not list((tmp_path / "temp").glob("*.mp4")), "sin temporales tras cancelar"
    # Reintentar genera el proxy
    client.post(f"/api/project/media/{media['id']}/retry", headers=H)
    _wait_jobs(client, timeout=120)
    assert client.get("/api/project/media", headers=H).json()["media"][0]["playable"]
