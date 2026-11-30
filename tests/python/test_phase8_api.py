"""Fase 8 por la API: exportación por segmentos con caché dentro de la cola de trabajos."""

import time

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC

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


def edit(client, **body):
    r = client.post("/api/project/edit", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def wait_job(client, job_id, timeout=240):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.2)
    raise TimeoutError


@pytest.fixture
def project16(client, media_files):
    """44 segundos: 22 clips de 2 s de sync.mp4, cada uno desde otro punto del origen (ningún trozo se repite)."""
    client.post("/api/projects", json={"name": "Fase 8"}, headers=H)
    imp = client.post("/api/project/media/import", headers=H, json={"paths": [str(media_files["sync.mp4"])]}).json()
    mid = imp["imported"][0]["id"]
    for k in range(22):
        edit(client, op="clip.add", media_id=mid, start=k * 2 * SEC, source_in=(k % 12) * SEC // 2, duration=2 * SEC)
    return mid


def export(client, **kw):
    r = client.post("/api/project/export", json={"profile_id": "review-540p", "name": "t", **kw}, headers=H)
    assert r.status_code == 200, r.text
    job = wait_job(client, r.json()["id"])
    assert job["status"] == "done", job
    return job["result"]


def test_segmented_export_through_the_queue_reuses_the_cache_and_can_be_cleared(client, project16):
    first = export(client, segments="on")
    assert first["ok"] and first["segments"]["total"] == 2 and first["segments"]["rendered"] == 2
    again = export(client, segments="on")
    assert again["segments"]["cached"] == 2 and again["segments"]["rendered"] == 0
    assert abs(again["duration_s"] - 44) <= 0.06
    cache = client.get("/api/exports/cache", headers=H).json()
    assert cache["files"] == 4 and cache["bytes"] > 0  # 2 trozos de video + el audio y su medición
    cleared = client.delete("/api/exports/cache", headers=H).json()
    assert cleared["files"] == 0
    assert export(client, segments="on")["segments"]["rendered"] == 2  # sin caché se vuelve a codificar


def test_off_and_auto_export_in_one_piece_when_the_montage_is_short(client, project16):
    assert "segments" not in export(client, segments="off")
    assert "segments" not in export(client)  # «auto»: 44 s no compensa
    bad = client.post("/api/project/export", json={"profile_id": "review-540p", "segments": "raro"}, headers=H)
    assert bad.status_code == 400 and bad.json()["code"] == "export.bad_segments"
