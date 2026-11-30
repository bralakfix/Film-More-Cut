"""Servicio de la biblioteca de recursos (etapa R3-2): lote de ediciones en un solo paso y vista previa de tarjeta."""

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def _clips(client):
    doc = client.get("/api/project", headers=H).json()["document"]
    return [c for t in doc["timeline"]["tracks"] for c in t["clips"]]


def test_a_batch_is_one_undo_step_and_fails_whole(client, media_files):
    client.post("/api/projects", json={"name": "Lote"}, headers=H)
    (m,) = client.post("/api/project/media/import", json={"paths": [str(media_files["frame.png"])]}, headers=H).json()["imported"]
    ids = [
        client.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": i * 2 * SEC, "duration": 2 * SEC},
                    headers=H).json()["info"]["clip_id"]
        for i in range(2)
    ]  # fmt: skip
    edits = [{"op": "clip.update", "clip_ids": [i], "params": {"effects": [{"plugin": "builtin.effect.blur"}]}} for i in ids]
    r = client.post("/api/project/edit-batch", json={"edits": edits, "label": "Efecto «Desenfoque» a 2 clips"}, headers=H)
    assert r.status_code == 200 and r.json()["label"] == "Efecto «Desenfoque» a 2 clips"
    assert all(c["params"]["effects"] == [{"plugin": "builtin.effect.blur"}] for c in _clips(client))
    client.post("/api/project/undo", headers=H)
    assert all("effects" not in (c.get("params") or {}) for c in _clips(client))  # un solo paso para los dos
    # Si una operación del lote falla, no se aplica ninguna
    bad = [edits[0], {"op": "clip.update", "clip_ids": ["no-existe"], "params": {"opacity": 0.5}}]
    r = client.post("/api/project/edit-batch", json={"edits": bad, "label": "Mal"}, headers=H)
    assert r.status_code == 400 and all("effects" not in (c.get("params") or {}) for c in _clips(client))
    for body in ({"edits": [], "label": "x"}, {"edits": edits, "label": "  "}, {"edits": "no", "label": "x"}):
        assert client.post("/api/project/edit-batch", json=body, headers=H).status_code == 400


def test_plugins_say_whether_they_have_a_card(client):
    """Desde A14 todos los plugins incluidos traen `preview.webp`, que se sirve como WebP; un plugin que no existe da un
    error claro. El caso «plugin sin tarjeta» se prueba aparte, sobre `card_file`."""
    plugins = client.get("/api/plugins", headers=H).json()["plugins"]
    builtin = [p for p in plugins if p["source"] == "builtin"]
    assert builtin and all(p["has_card"] for p in builtin)
    r = client.get(f"/api/plugins/{builtin[0]['id']}/card", headers=H)
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp" and r.content[:4] == b"RIFF"
    assert r.content[8:12] == b"WEBP"
    r = client.get("/api/plugins/no.existe/card", headers=H)
    assert r.status_code == 400 and "no está instalado" in r.json()["user_message"]


def test_a_plugin_without_card_file_has_none(tmp_path):
    from vedit_backend.graphics_service import GraphicsService

    class Rec:
        folder = tmp_path

    assert GraphicsService.card_file(Rec()) is None
    (tmp_path / "preview.webp").write_bytes(b"RIFF")
    assert GraphicsService.card_file(Rec()) == tmp_path / "preview.webp"
    Rec.folder = None
    assert GraphicsService.card_file(Rec()) is None
