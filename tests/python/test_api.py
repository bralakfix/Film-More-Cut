import pytest
from fastapi.testclient import TestClient

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import Capability, CapabilityRegistry
from vedit_core.schemas import validate


def _fake_registry() -> CapabilityRegistry:
    reg = CapabilityRegistry()
    reg.register(
        "fake",
        "M05",
        lambda: [
            Capability("ffmpeg", "M05", "FFmpeg", "available", provides=["filter.xfade"]),
        ],
    )
    return reg


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(token="secreto", data_dir=tmp_path), registry=_fake_registry())) as c:
        yield c


def test_token_required(client):
    assert client.get("/api/health").status_code == 401
    assert client.get("/api/health", headers={TOKEN_HEADER: "otro"}).status_code == 401


def test_health(client):
    r = client.get("/api/health", headers={TOKEN_HEADER: "secreto"})
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_capabilities_match_schema(client):
    r = client.get("/api/capabilities", headers={TOKEN_HEADER: "secreto"})
    assert r.status_code == 200
    validate("capability", r.json())


def test_modules_and_plugins(client):
    h = {TOKEN_HEADER: "secreto"}
    mods = client.get("/api/modules", headers=h).json()
    assert len(mods["modules"]) == 21
    plugins = client.get("/api/plugins", headers=h).json()["plugins"]
    crossfade = next(p for p in plugins if p["id"] == "builtin.transition.crossfade")
    assert crossfade["status"] == "loaded"


@pytest.mark.integration
def test_system_info_real(client):
    info = client.get("/api/system", headers={TOKEN_HEADER: "secreto"}).json()
    assert info["ram"]["total_gb"] > 0
    assert info["storage"]["free_gb"] > 0
