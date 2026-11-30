"""Etapa 4 del plan A–H · mover una nota a otro instante del medio original (`PATCH …/comments/{id}` con `source_time`).

Conserva id, texto, tipo, estado y el `timeline_time` guardado; valida que el instante esté dentro del medio; se
deshace y se rehace. Medios generados por las pruebas (nunca datos del usuario)."""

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
    with TestClient(create_app(Settings(token="t", data_dir=tmp_path), registry=CapabilityRegistry())) as c:
        yield c


def call(client, method, path, status=200, **kw):
    r = client.request(method, path, headers=H, **kw)
    assert r.status_code == status, f"{method} {path}: {r.text}"
    return r.json()


@pytest.fixture
def media(client, media_files):
    call(client, "POST", "/api/projects", json={"name": "Notas"})
    return call(client, "POST", "/api/project/media/import", json={"paths": [str(media_files["sync.mp4"])]})["imported"][0]


def note(client, cid):
    return next(c for c in call(client, "GET", "/api/project/comments")["comments"] if c["id"] == cid)


def test_moving_a_note_keeps_everything_but_its_anchor_and_can_be_undone(client, media):
    created = call(client, "POST", "/api/project/comments/on-media",
                   json={"text": "Buen remate", "type": "cut", "media_id": media["id"], "source_time": 2 * SEC})  # fmt: skip
    cid = created["comment_id"]
    call(client, "PATCH", f"/api/project/comments/{cid}", json={"status": "processed", "result": "Interpretada"})
    before = note(client, cid)

    call(client, "PATCH", f"/api/project/comments/{cid}", json={"source_time": 4 * SEC})
    after = note(client, cid)
    assert after["anchor"] == {"media_id": media["id"], "clip_id": None, "source_time": 4 * SEC}
    for key in ("id", "text", "type", "status", "result", "timeline_time", "created_at"):
        assert after[key] == before[key], key
    history = call(client, "GET", "/api/project/history")["history"]
    assert "instante del original" in history[0]["label"]

    call(client, "POST", "/api/project/undo")
    assert note(client, cid)["anchor"]["source_time"] == 2 * SEC
    call(client, "POST", "/api/project/redo")
    assert note(client, cid)["anchor"]["source_time"] == 4 * SEC


def test_the_instant_must_be_inside_the_medium(client, media):
    cid = call(client, "POST", "/api/project/comments/on-media",
               json={"text": "Idea", "media_id": media["id"], "source_time": SEC})["comment_id"]  # fmt: skip
    for value in (-1, media["duration"] + 1):
        r = call(client, "PATCH", f"/api/project/comments/{cid}", status=400, json={"source_time": value})
        assert r["code"].endswith("bad_argument")
    assert call(client, "PATCH", f"/api/project/comments/{cid}", json={"source_time": media["duration"]})
    r = call(client, "PATCH", f"/api/project/comments/{cid}", status=400, json={"source_time": SEC, "time": 0})
    assert r["code"].endswith("bad_argument")
    assert note(client, cid)["anchor"]["source_time"] == media["duration"]


def test_a_comment_without_a_medium_cannot_be_moved_in_the_original(client, media):
    # Un comentario en un hueco de la línea de tiempo (sin clip debajo) no tiene medio original.
    cid = call(client, "POST", "/api/project/comments", json={"text": "Aquí falta algo", "time": 0})["comment_id"]
    r = call(client, "PATCH", f"/api/project/comments/{cid}", status=400, json={"source_time": SEC})
    assert r["code"].endswith("no_anchor")


def test_in_the_timeline_the_note_follows_its_new_anchor(client, media):
    call(client, "POST", "/api/project/edit", json={"op": "clip.add", "media_id": media["id"], "start": 10 * SEC})
    cid = call(client, "POST", "/api/project/comments/on-media",
               json={"text": "Ojo", "media_id": media["id"], "source_time": 1 * SEC})["comment_id"]  # fmt: skip
    first = note(client, cid)
    assert first["time"] == 11 * SEC and first["orphaned"] is False
    call(client, "PATCH", f"/api/project/comments/{cid}", json={"source_time": 3 * SEC})
    moved = note(client, cid)
    assert moved["time"] == 13 * SEC  # se ve donde está ese contenido ahora
    assert moved["timeline_time"] == first["timeline_time"]  # el valor guardado no cambia
