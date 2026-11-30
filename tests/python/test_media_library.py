"""Fase 11: organizar la biblioteca de medios (carpetas, etiquetas y favoritos). Son datos del proyecto: los archivos no
se mueven; todo se deshace y el documento sigue cumpliendo el esquema."""

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import edit, make_doc

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.schemas import validate
from vedit_engine.timeline import TimelineError

H = {TOKEN_HEADER: "t"}


@pytest.fixture
def doc(media_files):
    d, ids = make_doc({"a": media_files["frame.png"], "b": media_files["frame.png"]}, ["a", "b"])
    return d, ids


def _m(d, mid):
    return next(m for m in d["media"] if m["id"] == mid)


def test_folders_tags_and_favorites(doc):
    d, ids = doc
    a, b = ids["a"], ids["b"]
    d, _ = edit(d, op="media.organize", media_ids=[a, b], folder="Entrevistas")  # la carpeta se crea sola
    assert d["media_folders"] == ["Entrevistas"] and _m(d, a)["folder"] == "Entrevistas"
    d, _ = edit(d, op="media.organize", media_ids=[a], favorite=True, add_tags=["plano  general", "Día 1"])
    assert _m(d, a)["favorite"] is True and _m(d, a)["tags"] == ["plano general", "Día 1"]
    d, _ = edit(d, op="media.organize", media_ids=[a], add_tags=["día 1"], remove_tags=["PLANO GENERAL"])  # sin repetir
    assert _m(d, a)["tags"] == ["Día 1"]
    d, _ = edit(d, op="media.folder.add", name="Recursos")
    with pytest.raises(TimelineError):
        edit(d, op="media.folder.add", name="recursos")  # ya existe (sin distinguir mayúsculas)
    d, _ = edit(d, op="media.folder.rename", name="entrevistas", new_name="Entrevistas 2026")
    assert d["media_folders"] == ["Entrevistas 2026", "Recursos"] and _m(d, b)["folder"] == "Entrevistas 2026"
    with pytest.raises(TimelineError):
        edit(d, op="media.folder.rename", name="Recursos", new_name="entrevistas 2026")
    d, _ = edit(d, op="media.folder.delete", name="Entrevistas 2026")  # los medios se quedan, sin carpeta
    assert d["media_folders"] == ["Recursos"] and "folder" not in _m(d, a) and len(d["media"]) == 2
    d, _ = edit(d, op="media.organize", media_ids=[a], favorite=False, remove_tags=["Día 1"])
    assert "favorite" not in _m(d, a) and "tags" not in _m(d, a)
    for bad in ({"folder": ""}, {"add_tags": ["x" * 31]}, {"favorite": "sí"}, {"add_tags": [f"t{i}" for i in range(21)]}):
        with pytest.raises(TimelineError):
            edit(d, op="media.organize", media_ids=[a], **bad)
    with pytest.raises(TimelineError):
        edit(d, op="media.organize", media_ids=["no-existe"], favorite=True)


def test_a_media_cannot_point_to_a_missing_folder(doc):
    d, ids = doc
    d, _ = edit(d, op="media.organize", media_ids=[ids["a"]], folder="Uno")
    broken = {**d, "media_folders": []}
    with pytest.raises(TimelineError):
        edit(broken, op="media.folder.add", name="Otra")


@pytest.mark.integration
def test_api_organizing_is_undoable_and_saved_with_the_schema(tmp_path, media_files):
    app = create_app(Settings(token="t", data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        c.post("/api/projects", json={"name": "Biblioteca"}, headers=H)
        (m,) = c.post("/api/project/media/import", json={"paths": [str(media_files["frame.png"])]}, headers=H).json()["imported"]
        r = c.post("/api/project/edit", json={"op": "media.organize", "media_ids": [m["id"]], "folder": "Fondos", "favorite": True,
                                              "add_tags": ["cielo"]}, headers=H)  # fmt: skip
        assert r.status_code == 200, r.text
        doc = c.get("/api/project", headers=H).json()["document"]
        validate("project", doc)
        assert doc["media_folders"] == ["Fondos"] and doc["media"][0]["tags"] == ["cielo"] and doc["media"][0]["favorite"]
        assert c.get("/api/project/history", headers=H).json()["history"][0]["label"] == "Organizar medio"
        c.post("/api/project/undo", headers=H)
        doc = c.get("/api/project", headers=H).json()["document"]
        assert doc.get("media_folders", []) == [] and not {"folder", "tags", "favorite"} & set(doc["media"][0])
