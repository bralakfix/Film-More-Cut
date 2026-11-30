"""Reintentar tareas por la API (etapa 1 del plan A–H), con FFmpeg real y medios de prueba generados (nunca datos del
usuario): la exportación reintentada usa la instantánea del montaje, no sobrescribe archivos y se niega si un medio
cambió; el reintento exige el mismo proyecto abierto; las herramientas de clip revalidan el clip."""

import hashlib
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.schemas import validate
from vedit_engine.media.probe import probe

pytestmark = pytest.mark.integration
H = {TOKEN_HEADER: "t"}
FINAL = ("done", "failed", "cancelled")


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(token="t", data_dir=tmp_path), registry=CapabilityRegistry())


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def jobs(client):
    return client.get("/api/jobs", headers=H).json()["jobs"]


def wait_all(client, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = jobs(client)
        if all(j["status"] in FINAL for j in current):
            return current
        time.sleep(0.2)
    raise TimeoutError


def wait_job(client, job_id, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next((j for j in jobs(client) if j["id"] == job_id), None)
        if job and job["status"] in FINAL:
            return job
        time.sleep(0.2)
    raise TimeoutError(job_id)


def edit(client, **body):
    r = client.post("/api/project/edit", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def import_media(client, *paths):
    r = client.post("/api/project/media/import", headers=H, json={"paths": [str(p) for p in paths]})
    assert r.status_code == 200, r.text
    wait_all(client)
    return {Path(m["path"]).name: m["id"] for m in client.get("/api/project/media", headers=H).json()["media"]}


@contextmanager
def queue_full(app, resource="cpu_heavy"):
    """Ocupa el cupo de un recurso para que lo que se pida se quede EN COLA (y se pueda cancelar sin carreras)."""
    q = app.state.workspace.queue
    with q._cv:
        saved = q._in_use[resource]
        q._in_use[resource] = q._capacity[resource]
    try:
        yield
    finally:
        with q._cv:
            q._in_use[resource] = saved
            q._cv.notify_all()


def cancelled_while_queued(client, app, url, body):
    with queue_full(app):
        r = client.post(url, json=body, headers=H)
        assert r.status_code == 200, r.text
        job = r.json().get("job") or r.json()
        cancelled = client.post(f"/api/jobs/{job['id']}/cancel", headers=H).json()
    assert cancelled["status"] == "cancelled" and cancelled["started_at"] is None
    return cancelled


def retry(client, job_id):
    return client.post(f"/api/jobs/{job_id}/retry", headers=H)


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_retried_export_uses_its_snapshot_and_never_overwrites(client, app, media_files):
    client.post("/api/projects", json={"name": "Reintentos"}, headers=H)
    ids = import_media(client, media_files["sync.mp4"])
    clip = edit(client, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=3 * SEC)["info"]["clip_id"]
    body = {"profile_id": "review-540p", "name": "Reintento"}

    first = client.post("/api/project/export", json=body, headers=H).json()
    first = wait_job(client, first["id"])
    assert first["status"] == "done", first["error"]
    first_path, first_hash = first["result"]["path"], sha(first["result"]["path"])

    cancelled = cancelled_while_queued(client, app, "/api/project/export", body)
    assert cancelled["retryable"] is True
    # El montaje cambia después de pedirla: el reintento exporta lo que se pidió (3 s), no esto (1 s).
    edit(client, op="clip.trim", clip_id=clip, edge="end", time=SEC)

    r = retry(client, cancelled["id"])
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["retry_of"] == cancelled["id"] and new["type"] == "render.export"
    assert new["params"]["document"] == cancelled["params"]["document"]
    assert new["params"]["settings"] == cancelled["params"]["settings"]
    original = next(j for j in jobs(client) if j["id"] == cancelled["id"])
    assert original["retried_by"] == new["id"] and original["status"] == "cancelled"

    done = wait_job(client, new["id"])
    assert done["status"] == "done", done["error"]
    validate("job", done)
    out = done["result"]["path"]
    assert out != first_path and Path(out).name == "Reintento (2).mp4"
    assert sha(first_path) == first_hash, "el reintento no puede tocar la exportación anterior"
    assert abs(probe(out)["duration"] / SEC - 3.0) < 0.1

    assert retry(client, cancelled["id"]).json()["code"] == "job.already_retried"
    assert retry(client, done["id"]).json()["code"] == "job.not_finished"
    assert retry(client, "no-existe").json()["code"] == "job.unknown"


def test_retry_refuses_when_a_media_file_changed(client, app, media_files, tmp_path):
    copy = tmp_path / "copia.mp4"
    shutil.copyfile(media_files["sync.mp4"], copy)
    client.post("/api/projects", json={"name": "Medio cambiado"}, headers=H)
    ids = import_media(client, copy)
    edit(client, op="clip.add", media_id=ids["copia.mp4"], start=0, duration=2 * SEC)
    cancelled = cancelled_while_queued(client, app, "/api/project/export", {"profile_id": "review-540p"})

    with copy.open("ab") as f:  # otro contenido con el mismo nombre
        f.write(b"\0" * 4096)
    before = len(jobs(client))
    r = retry(client, cancelled["id"])
    assert r.status_code == 400 and r.json()["code"] == "media.changed"
    assert len(jobs(client)) == before
    assert "retried_by" not in next(j for j in jobs(client) if j["id"] == cancelled["id"])

    copy.unlink()
    assert retry(client, cancelled["id"]).json()["code"] == "media.offline"


def test_retry_needs_the_same_project_open(client, app, media_files):
    client.post("/api/projects", json={"name": "Proyecto A"}, headers=H)
    ids = import_media(client, media_files["sync.mp4"])
    edit(client, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=SEC)
    cancelled = cancelled_while_queued(client, app, "/api/project/export", {"profile_id": "review-540p"})
    client.post("/api/projects", json={"name": "Proyecto B"}, headers=H)
    r = retry(client, cancelled["id"])
    assert r.status_code == 400 and r.json()["code"] == "job.other_project"


def test_clip_tools_revalidate_the_clip(client, app, media_files):
    client.post("/api/projects", json={"name": "Herramientas"}, headers=H)
    ids = import_media(client, media_files["sync.mp4"])
    clip = edit(client, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)["info"]["clip_id"]

    # Escenas: se reintenta y termina.
    scenes = cancelled_while_queued(client, app, f"/api/project/clips/{clip}/scenes", {})
    r = retry(client, scenes["id"])
    assert r.status_code == 200, r.text
    assert wait_job(client, r.json()["id"])["status"] == "done"

    # Invertir: un reintento sobre un clip que YA está invertido lo devolvería al original; se niega.
    pending = cancelled_while_queued(client, app, f"/api/project/clips/{clip}/reverse", {})
    reversed_job = client.post(f"/api/project/clips/{clip}/reverse", json={}, headers=H).json()["job"]
    assert wait_job(client, reversed_job["id"])["status"] == "done"
    r = retry(client, pending["id"])
    assert r.status_code == 400 and r.json()["code"] == "job.retry_stale"

    # Sin el clip no hay nada que reintentar.
    stale = cancelled_while_queued(client, app, f"/api/project/clips/{clip}/scenes", {})
    edit(client, op="clip.delete", clip_ids=[clip])
    r = retry(client, stale["id"])
    assert r.status_code == 400 and r.json()["code"] == "job.retry_stale"


def test_derived_jobs_are_not_retryable(client, media_files):
    client.post("/api/projects", json={"name": "Derivados"}, headers=H)
    import_media(client, media_files["sync.mp4"])
    derived = [j for j in jobs(client) if j["type"] in ("media.thumbs", "media.waveform", "media.proxy")]
    assert derived and not any(j["retryable"] for j in derived)
