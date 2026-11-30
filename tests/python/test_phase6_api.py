"""Fase 6 por la API: catálogo de plugins, shaders, recursos y una exportación completa con gráficos, transición y efectos."""

import time

import pytest
from fastapi.testclient import TestClient
from p6_helpers import ensure_renderer, frame_rgb, solid_video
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


def wait_jobs(client, timeout=240):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        jobs = client.get("/api/jobs", headers=H).json()["jobs"]
        if jobs and all(j["status"] in ("done", "failed", "cancelled") for j in jobs):
            return jobs
        time.sleep(0.2)
    raise TimeoutError


def edit(client, **body):
    r = client.post("/api/project/edit", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_plugin_catalog_exposes_schemas_and_fidelity(tmp_path):
    # Con el registro de capacidades real: los plugins dependen de filtros de FFmpeg (filter.gblur, filter.xfade…).
    with TestClient(create_app(Settings(token="t", data_dir=tmp_path))) as client:
        plugins = client.get("/api/plugins", headers=H).json()["plugins"]
    by_type = {}
    for p in plugins:
        by_type.setdefault(p["type"], []).append(p)
    assert len(by_type["effect"]) >= 10 and len(by_type["transition"]) >= 11 and len(by_type["graphics_template"]) >= 12
    assert all(p["status"] == "loaded" for p in plugins if p["source"] == "builtin"), [
        p["id"] for p in plugins if p["status"] != "loaded"
    ]
    blur = next(p for p in plugins if p["id"] == "builtin.effect.blur")
    assert blur["config_schema"]["properties"]["amount"]["maximum"] == 40
    assert (
        blur["preview"] == "approximate"
        and next(p for p in plugins if p["id"] == "builtin.effect.grayscale")["preview"] == "exact"
    )
    assert next(p for p in plugins if p["id"] == "builtin.effect.chroma-key")["alpha"] is True


def test_shaders_are_served_for_loaded_plugins_only(client):
    r = client.get("/api/plugins/builtin.transition.wipeleft/shader", headers=H)
    assert r.status_code == 200 and "vec4 transition" in r.text
    assert "vec4 effect" in client.get("/api/plugins/builtin.effect.sepia/shader", headers=H).text
    assert (
        client.get("/api/plugins/builtin.graphics.title/shader", headers=H).status_code == 400
    )  # las plantillas no tienen shader
    assert client.get("/api/plugins/no.existe.x/shader", headers=H).status_code == 400
    assert client.get("/api/plugins/builtin.effect.sepia/shader").status_code == 401  # sin token


def test_assets_only_serve_images_inside_the_assets_folder(client, root):
    probe = root / "assets" / "graphics" / "_probe.png"
    probe.write_bytes(b"\x89PNG\r\n\x1a\n")
    try:
        assert client.get("/api/assets/graphics/_probe.png", headers=H).status_code == 200
        assert client.get("/api/assets/fonts/fonts.json", headers=H).status_code == 400  # no es una imagen
        assert client.get("/api/assets/..%2Fpyproject.toml", headers=H).status_code == 400
        assert client.get("/api/assets/../pyproject.toml", headers=H).status_code in (400, 404)
        assert client.get("/api/assets/graphics/no-existe.png", headers=H).status_code == 400
    finally:
        probe.unlink(missing_ok=True)


def test_full_export_with_a_graphic_a_transition_and_effects_through_the_job_queue(client, tmp_path):
    ensure_renderer()
    red = solid_video(tmp_path / "red.mp4", "red", audio=True)
    blue = solid_video(tmp_path / "blue.mp4", "blue", audio=True)
    client.post("/api/projects", json={"name": "Fase 6 completa"}, headers=H)
    r = client.post("/api/project/media/import", headers=H, json={"paths": [str(red), str(blue)]})
    ids = {m["path"].split("\\")[-1]: m["id"] for m in r.json()["imported"]}
    wait_jobs(client)
    a = edit(client, op="clip.add", media_id=ids["red.mp4"], start=0)["info"]
    b = edit(client, op="clip.add", media_id=ids["blue.mp4"], start=3 * SEC, track_id=a["track_id"])["info"]
    edit(client, op="transition.set", clip_id=b["clip_id"], plugin="builtin.transition.wipeleft", duration=SEC)
    edit(client, op="clip.update", clip_id=a["clip_id"], params={"effects": [{"plugin": "builtin.effect.grayscale"}]})
    edit(
        client,
        op="graphic.add",
        start=SEC // 2,
        duration=2 * SEC,
        template={"id": "builtin.graphics.title", "params": {"text": "Hola"}},
    )
    profile = next(
        p for p in client.get("/api/export/options", headers=H).json()["profiles"] if p["id"] == "review-540p"
    )
    job = client.post("/api/project/export", headers=H, json={"profile_id": profile["id"], "quality": "low"}).json()
    jobs = wait_jobs(client)
    done = next(j for j in jobs if j["id"] == job["id"])
    assert done["status"] == "done", done.get("error")
    report = done["result"]
    assert report["ok"] and abs(report["duration_s"] - 6.0) < 0.1
    from pathlib import Path

    out = Path(report["path"])
    gray = frame_rgb(out, 2.0).astype(int)[270, 300]  # el primer clip es rojo, pero con el efecto queda gris
    assert abs(gray[0] - gray[1]) < 6 and abs(gray[1] - gray[2]) < 6
    assert frame_rgb(out, 5.0).astype(int)[270, 300][2] > 200  # tras la transición: azul
    assert (tmp_path / "cache" / "scenes").is_dir()  # los fotogramas de los gráficos quedan en la caché
