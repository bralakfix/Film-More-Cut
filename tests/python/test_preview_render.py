"""Fase 11: vista previa renderizada de un tramo (540p como máximo, con el plan de la exportación). Se reutiliza si el
proyecto no cambió y se guardan solo las últimas."""

import pytest
from fastapi.testclient import TestClient
from test_api_edit import wait_jobs
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_backend.workspace import Workspace
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.media.probe import probe

H = {TOKEN_HEADER: "t"}


@pytest.mark.integration
def test_preview_render_is_reused_until_the_project_changes(tmp_path, media_files, monkeypatch):
    monkeypatch.setattr(Workspace, "PREVIEW_KEEP", 1)
    app = create_app(Settings(token="t", data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        c.post("/api/projects", json={"name": "Vista previa"}, headers=H)
        (m,) = c.post("/api/project/media/import", json={"paths": [str(media_files["sync.mp4"])]}, headers=H).json()["imported"]
        cid = c.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0}, headers=H).json()["info"]["clip_id"]
        first = c.post("/api/project/preview-render", json={"start": SEC, "end": 3 * SEC}, headers=H).json()
        assert first["job_id"] and not first["cached"]
        (job,) = wait_jobs(c, types={"render.preview"})
        assert job["status"] == "done", job["error"]
        assert job["result"]["key"] == first["key"]
        r = c.get(f"/api/preview-render/{first['key']}.mp4", headers=H)
        assert r.status_code == 200 and r.headers["content-type"] == "video/mp4" and len(r.content) > 1000
        path = tmp_path / "data" / "cache" / "preview" / f"{first['key']}.mp4"
        info = probe(path)
        assert info["video"]["height"] <= 540 and abs(info["duration"] / SEC - 2.0) < 0.15  # solo el tramo pedido

        again = c.post("/api/project/preview-render", json={"start": SEC, "end": 3 * SEC}, headers=H).json()
        assert again == {**first, "cached": True, "job_id": None}  # nada cambió: el mismo archivo, sin trabajo

        c.post("/api/project/edit", json={"op": "clip.update", "clip_ids": [cid], "params": {"opacity": 0.5}}, headers=H)
        check = c.post("/api/project/preview-render", json={"start": SEC, "end": 3 * SEC, "check_only": True}, headers=H).json()
        assert check["key"] != first["key"] and check["job_id"] is None and not check["cached"]  # está desfasado, sin renderizar
        c.post("/api/project/undo", headers=H)
        check = c.post("/api/project/preview-render", json={"start": SEC, "end": 3 * SEC, "check_only": True}, headers=H).json()
        assert check["key"] == first["key"] and check["cached"]  # deshecho: el render vuelve a estar al día
        c.post("/api/project/redo", headers=H)
        changed = c.post("/api/project/preview-render", json={"start": SEC, "end": 3 * SEC}, headers=H).json()
        assert changed["key"] != first["key"] and changed["job_id"]
        wait_jobs(c, types={"render.preview"})
        files = list((tmp_path / "data" / "cache" / "preview").glob("*.mp4"))
        assert [f.stem for f in files] == [changed["key"]]  # con PREVIEW_KEEP = 1 solo queda el último
        assert c.get(f"/api/preview-render/{first['key']}.mp4", headers=H).status_code == 404
        assert c.get("/api/preview-render/..%5Csecreto.mp4", headers=H).status_code == 404
        bad = c.post("/api/project/preview-render", json={"start": 3 * SEC, "end": SEC}, headers=H)
        assert bad.status_code == 400
