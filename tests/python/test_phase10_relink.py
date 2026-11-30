"""Fase 10 · relocalizar medios ausentes: uno a uno, buscando en una carpeta, y sustituir por otro archivo."""

import os
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

pytestmark = pytest.mark.integration
TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}
SEC = 705_600_000


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def _project_with(client, tmp_path, media_files, names):
    """Proyecto con copias de los medios (en «originales/») y un clip de cada uno en la línea de tiempo."""
    src = tmp_path / "originales"
    src.mkdir()
    copies = []
    for n in names:
        dst = src / n
        shutil.copy2(media_files[n], dst)
        copies.append(dst)
    client.post("/api/projects", json={"name": "Relink"}, headers=H)
    media = client.post("/api/project/media/import", json={"paths": [str(p) for p in copies]}, headers=H).json()["imported"]
    for m in media:
        dur = SEC if m["kind"] == "image" else min(m["duration"], 2 * SEC)
        r = client.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0, "duration": dur}, headers=H)
        assert r.status_code == 200, r.text
    return src, {m["id"]: m for m in media}


def _listing(client):
    return {m["id"]: m for m in client.get("/api/project/media", headers=H).json()["media"]}


def test_relocating_a_whole_folder_finds_moved_files_and_is_one_undoable_step(client, tmp_path, media_files):
    src, media = _project_with(client, tmp_path, media_files, ["sync.mp4", "tone.wav", "frame.png"])
    moved = tmp_path / "otro disco" / "proyecto" / "material"
    moved.parent.mkdir(parents=True)
    shutil.move(str(src), str(moved))
    assert not any(m["online"] for m in _listing(client).values())

    r = client.post("/api/project/media/relocate", json={"folder": str(tmp_path / "otro disco")}, headers=H).json()
    assert sorted(r["relinked"]) == sorted(media) and r["not_found"] == []
    listing = _listing(client)
    assert all(m["online"] and str(moved) in m["path"] for m in listing.values())
    history = client.get("/api/project/history", headers=H).json()["history"]
    assert history[0]["label"] == "Relocalizar 3 medios"
    client.post("/api/project/undo", headers=H)
    assert not any(m["online"] for m in _listing(client).values())  # deshacer vuelve a las rutas viejas


def test_a_copy_with_a_different_date_is_still_the_same_file(client, tmp_path, media_files):
    src, media = _project_with(client, tmp_path, media_files, ["sync.mp4"])
    (mid,) = media
    copy = tmp_path / "copia.mp4"
    shutil.copyfile(src / "sync.mp4", copy)  # copia sin conservar la fecha: la huella cambia
    os.utime(copy, (time.time() + 3600, time.time() + 3600))
    (src / "sync.mp4").unlink()
    r = client.post(f"/api/project/media/{mid}/relink", json={"path": str(copy)}, headers=H)
    assert r.status_code == 200 and r.json()["same_file"] is True
    assert _listing(client)[mid]["online"]


def test_a_different_file_needs_confirmation_and_must_fit_the_clips(client, tmp_path, media_files):
    src, media = _project_with(client, tmp_path, media_files, ["sync.mp4"])
    (mid,) = media
    other = media_files["clip_h264.mp4"]
    r = client.post(f"/api/project/media/{mid}/relink", json={"path": str(other)}, headers=H)
    assert r.status_code >= 400 and r.json()["code"] == "media.relink_mismatch"
    r = client.post(f"/api/project/media/{mid}/relink", json={"path": str(other), "allow_different": True}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["same_file"] is False and _listing(client)[mid]["path"] == str(other.resolve())
    wrong_kind = client.post(
        f"/api/project/media/{mid}/relink", json={"path": str(media_files["tone.wav"]), "allow_different": True}, headers=H
    )
    assert wrong_kind.json()["code"] == "media.relink_kind"


def test_files_with_the_same_name_but_other_content_are_not_taken(client, tmp_path, media_files):
    src, media = _project_with(client, tmp_path, media_files, ["sync.mp4"])
    (src / "sync.mp4").unlink()
    impostor = tmp_path / "busqueda" / "sync.mp4"
    impostor.parent.mkdir()
    shutil.copy2(media_files["clip_h264.mp4"], impostor)
    r = client.post("/api/project/media/relocate", json={"folder": str(impostor.parent)}, headers=H).json()
    assert r["relinked"] == [] and r["not_found"] == ["sync.mp4"]
