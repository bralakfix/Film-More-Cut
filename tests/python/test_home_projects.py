"""Pantalla de inicio: crear con relación de aspecto, resolución y fps, y catálogo de proyectos locales."""

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

H = {TOKEN_HEADER: "t"}


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token="t", data_dir=tmp_path), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def wait_jobs(client, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        jobs = client.get("/api/jobs", headers=H).json()["jobs"]
        if all(j["status"] in ("done", "failed", "cancelled") for j in jobs):
            return jobs
        time.sleep(0.2)
    raise TimeoutError


def local(client) -> dict[str, dict]:
    r = client.get("/api/projects/local", headers=H)
    assert r.status_code == 200, r.text
    return {p["name"]: p for p in r.json()["projects"]}


def test_new_project_takes_the_chosen_aspect_resolution_and_fps(client):
    r = client.post("/api/projects", headers=H,
                    json={"name": "Vertical", "settings": {"width": 1080, "height": 1920, "fps": {"num": 60, "den": 1}}})  # fmt: skip
    assert r.status_code == 200, r.text
    s = r.json()["document"]["settings"]
    assert (s["width"], s["height"], s["fps"]) == (1080, 1920, {"num": 60, "den": 1})
    assert r.json()["can_undo"] is False  # son los ajustes de partida, no una operación que deshacer
    plain = client.post("/api/projects", headers=H, json={"name": "Por defecto"}).json()["document"]["settings"]
    assert (plain["width"], plain["height"], plain["fps"]) == (1920, 1080, {"num": 30, "den": 1})


def test_the_chosen_format_survives_the_first_video_and_the_default_flow_still_adopts_it(client, media_files):
    def first_clip(settings):
        body = {"name": "Formato", **({"settings": settings} if settings else {})}
        doc = client.post("/api/projects", headers=H, json=body).json()["document"]
        media = client.post("/api/project/media/import", headers=H, json={"paths": [str(media_files["sync.mp4"])]})
        wait_jobs(client)
        r = client.post("/api/project/edit", headers=H,
                        json={"op": "clip.add", "media_id": media.json()["imported"][0]["id"], "start": 0, "duration": SEC})
        assert r.status_code == 200, r.text
        return doc["settings"], r.json()["document"]["settings"]

    chosen, after = first_clip({"width": 1080, "height": 1920, "fps": {"num": 30, "den": 1}})
    assert chosen["format_locked"] is True and (after["width"], after["height"]) == (1080, 1920)
    _, adopted = first_clip(None)  # sin elegir: el proyecto toma el formato del vídeo, como antes
    probe = client.get("/api/project/media", headers=H).json()["media"][0]["probe"]["video"]
    assert "format_locked" not in adopted and (adopted["width"], adopted["height"]) == (probe["width"], probe["height"])


@pytest.mark.parametrize(
    ("settings", "code"),
    [
        ({"width": 1081, "height": 1920}, "project.bad_settings"),  # impar
        ({"width": 8000, "height": 1080}, "timeline.bad_argument"),  # fuera de 16-7680 (la regla del inspector)
        ({"fps": {"num": 5, "den": 1}}, "timeline.bad_argument"),  # fuera de 10-120
    ],
)
def test_invalid_settings_are_rejected_and_create_nothing(client, tmp_path, settings, code):
    r = client.post("/api/projects", headers=H, json={"name": "Mal", "settings": settings})
    assert r.status_code == 400 and r.json()["code"] == code
    assert not list((tmp_path / "projects").glob("*/*.vedit")) if (tmp_path / "projects").exists() else True
    assert client.get("/api/projects", headers=H).json()["current"] is None


def test_local_catalog_reads_real_data_thumbnail_and_states(client, tmp_path, media_files):
    client.post("/api/projects", headers=H, json={"name": "Vacío", "settings": {"width": 1080, "height": 1080}})
    client.post("/api/projects", headers=H, json={"name": "Con clip"})
    media = client.post("/api/project/media/import", headers=H, json={"paths": [str(media_files["sync.mp4"])]})
    media_id = media.json()["imported"][0]["id"]
    wait_jobs(client)
    r = client.post("/api/project/edit", headers=H, json={"op": "clip.add", "media_id": media_id, "start": 0, "duration": 3 * SEC})
    assert r.status_code == 200, r.text
    # Un archivo dañado en la carpeta de proyectos y un reciente que ya no existe
    bad = tmp_path / "projects" / "roto" / "roto.vedit"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"esto no es SQLite")
    gone = tmp_path / "fuera" / "perdido.vedit"
    gone.parent.mkdir()
    client.post("/api/projects", headers=H, json={"name": "Perdido"})
    perdido = client.get("/api/projects", headers=H).json()["current"]["path"]
    client.post("/api/projects/close", headers=H)
    Path(perdido).rename(gone)  # movido fuera: el reciente apunta a una ruta que ya no existe

    items = local(client)
    empty, full = items["Vacío"], items["Con clip"]
    assert (empty["width"], empty["height"], empty["clip_count"], empty["has_thumb"]) == (1080, 1080, 0, False)
    assert full["clip_count"] == 1 and full["duration_s"] == 3.0 and full["media_count"] == 1
    assert full["state"] == "ok" and full["has_thumb"] is True and full["thumb_kind"] == "video"
    assert items["roto"]["state"] == "damaged"
    missing = next(p for p in items.values() if p["path"] == perdido)
    assert missing["state"] == "missing" and missing["source"] == "recent"

    thumb = client.get("/api/projects/thumb", headers=H, params={"path": full["path"]})
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    outside = client.get("/api/projects/thumb", headers=H, params={"path": str(media_files["sync.mp4"])})
    assert outside.status_code == 404  # solo proyectos del catálogo

    assert client.delete("/api/projects/recent", headers=H, params={"path": perdido}).status_code == 200
    assert all(p["path"] != perdido for p in local(client).values())


def test_catalog_sees_the_latest_edit_of_the_open_project(client):
    client.post("/api/projects", headers=H, json={"name": "Vivo"})
    assert local(client)["Vivo"]["is_open"] is True
    client.post("/api/project/edit", headers=H, json={"op": "track.add", "kind": "video"})
    client.post("/api/project/edit", headers=H, json={"op": "settings.update", "width": 1280, "height": 720})
    assert (local(client)["Vivo"]["width"], local(client)["Vivo"]["height"]) == (1280, 720)


def test_reading_the_catalog_changes_neither_the_project_nor_its_date(client):
    path = client.post("/api/projects", headers=H, json={"name": "Quieto"}).json()["path"]
    client.post("/api/project/edit", headers=H, json={"op": "track.add", "kind": "video"})
    client.post("/api/projects/close", headers=H)
    before = Path(path).stat()
    first = local(client)["Quieto"]["modified_at"]
    time.sleep(1.2)  # si la lectura tocara el -wal o el -shm, la fecha mostrada cambiaría
    client.app.state.workspace.catalog._cache.clear()  # obliga a volver a leer el archivo
    assert local(client)["Quieto"]["modified_at"] == first
    after = Path(path).stat()
    assert (after.st_mtime_ns, after.st_size) == (before.st_mtime_ns, before.st_size)


def test_a_missing_media_file_is_reported(client, tmp_path, media_files):
    copy = tmp_path / "copia.mp4"
    copy.write_bytes(media_files["sync.mp4"].read_bytes())
    client.post("/api/projects", headers=H, json={"name": "Medios"})
    client.post("/api/project/media/import", headers=H, json={"paths": [str(copy)]})
    wait_jobs(client)
    client.post("/api/projects/close", headers=H)
    copy.unlink()
    item = local(client)["Medios"]
    assert item["state"] == "missing_media" and item["missing_media"] == 1
