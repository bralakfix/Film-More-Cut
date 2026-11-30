"""Exportación E3: perfiles del usuario («Guardar como perfil»). Se guardan aparte de los de fábrica, con el mismo
esquema; los de fábrica no se pueden pisar ni borrar; un perfil guardado exporta igual que los ajustes de los que salió."""

import json
import time

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC, stream_info

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_core.paths import get_paths
from vedit_engine.render.profiles import (
    ExportSettings,
    delete_user_profile,
    get_profile,
    load_profiles,
    save_user_profile,
)

FACTORY = get_paths().config / "export-profiles"
TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}


def test_a_saved_profile_keeps_the_effective_settings_and_reads_back_the_same(tmp_path):
    base = get_profile(FACTORY, "youtube-1080p")
    st = ExportSettings.from_profile(base, container="mkv", encoder="hevc_nvenc", width=1280, height=720,
                                     fps={"num": 25, "den": 1}, quality="medium", bitrate_kbps=6000, loudness_lufs=-16.0)  # fmt: skip
    saved = save_user_profile(tmp_path, "Mi canal: 720p", st, "Para el canal")
    assert saved["id"] == "mio-mi-canal-720p" and saved["user"]
    again = ExportSettings.from_profile(get_profile(FACTORY, saved["id"], tmp_path))
    for field in ("width", "height", "fps", "encoder", "quality", "bitrate_kbps", "loudness_lufs", "container", "fit"):
        assert getattr(again, field) == getattr(st, field), field
    on_disk = json.loads((tmp_path / "mio-mi-canal-720p.json").read_text(encoding="utf-8"))
    assert "user" not in on_disk and on_disk["name"] == "Mi canal: 720p"  # mismo esquema que los de fábrica


def test_user_profiles_go_after_the_factory_ones_and_the_same_name_replaces(tmp_path):
    st = ExportSettings.from_profile(get_profile(FACTORY, "review-540p"), container="gif")
    save_user_profile(tmp_path, "Ñandú rápido", st)
    save_user_profile(tmp_path, "ñandu rapido", ExportSettings.from_profile(get_profile(FACTORY, "review-540p"), container="mp3"))
    profiles = load_profiles(FACTORY, tmp_path)
    user = [p for p in profiles if p.get("user")]
    assert [p["id"] for p in user] == ["mio-nandu-rapido"] and user[0]["container"] == "mp3"  # sustituido
    assert profiles[: len(profiles) - 1] == load_profiles(FACTORY)  # los de fábrica, primero e intactos
    assert ExportSettings.from_profile(user[0]).encoder == ""  # solo audio: sin codificador de vídeo


def test_factory_profiles_cannot_be_overwritten_or_deleted_and_bad_names_are_refused(tmp_path):
    st = ExportSettings.from_profile(get_profile(FACTORY, "youtube-1080p"))
    saved = save_user_profile(tmp_path, "youtube-1080p", st)
    assert saved["id"] == "mio-youtube-1080p"  # el prefijo impide pisar uno de fábrica
    (tmp_path / "youtube-1080p.json").write_text((FACTORY / "youtube-1080p.json").read_text(encoding="utf-8"), encoding="utf-8")
    assert [p["id"] for p in load_profiles(FACTORY, tmp_path) if p.get("user")] == ["mio-youtube-1080p"]  # sin prefijo: no cuenta
    for bad in ("youtube-1080p", "mio-no-existe", "mio-../../x"):
        with pytest.raises(VeditError) as exc:
            delete_user_profile(tmp_path, bad)
        assert exc.value.code == "export.unknown_profile"
    for name in ("", "   ", "x" * 61):
        with pytest.raises(VeditError) as exc:
            save_user_profile(tmp_path, name, st)
        assert exc.value.code == "export.bad_profile_name"
    delete_user_profile(tmp_path, "mio-youtube-1080p")
    assert not (tmp_path / "mio-youtube-1080p.json").exists() and (FACTORY / "youtube-1080p.json").exists()


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def _wait(client, job_id, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.25)
    raise TimeoutError(job_id)


@pytest.mark.integration
def test_api_saves_lists_exports_with_and_deletes_a_user_profile(client, media_files):
    r = client.post("/api/export/profiles", json={"profile_id": "review-540p", "profile_name": "Prueba 400", "width": 400,
                                                   "height": 224, "fps": {"num": 24, "den": 1}, "container": "mov",
                                                   "range": {"start": 0, "end": SEC}, "folder": "D:\\no-se-guarda"},
                    headers=H)  # fmt: skip
    assert r.status_code == 200, r.text
    profile = r.json()["profile"]
    assert profile["id"] == "mio-prueba-400" and "range" not in profile and "folder" not in profile
    listed = {p["id"]: p for p in client.get("/api/export/options", headers=H).json()["profiles"]}
    assert listed["mio-prueba-400"]["user"] and not listed["youtube-1080p"].get("user")
    bad = client.post("/api/export/profiles", json={"profile_id": "review-540p", "profile_name": "Impar", "width": 401},
                      headers=H)  # fmt: skip
    assert bad.json()["code"] == "export.bad_size"  # se valida igual que al exportar

    client.post("/api/projects", json={"name": "E3"}, headers=H)
    (m,) = client.post("/api/project/media/import", json={"paths": [str(media_files["sync.mp4"])]}, headers=H).json()["imported"]
    client.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0, "duration": SEC}, headers=H)
    job = client.post("/api/project/export", json={"profile_id": "mio-prueba-400", "name": "con perfil"}, headers=H).json()
    done = _wait(client, job["id"])
    assert done["status"] == "done", done["error"]
    assert done["result"]["path"].endswith(".mov")
    video = next(s for s in stream_info(done["result"]["path"])["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"], video["avg_frame_rate"]) == (400, 224, "24/1")

    assert client.delete("/api/export/profiles/youtube-1080p", headers=H).json()["code"] == "export.unknown_profile"
    left = client.delete("/api/export/profiles/mio-prueba-400", headers=H).json()["profiles"]
    assert "mio-prueba-400" not in {p["id"] for p in left} and "youtube-1080p" in {p["id"] for p in left}
