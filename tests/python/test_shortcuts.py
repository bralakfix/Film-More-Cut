"""Fase 11: atajos de teclado del usuario (solo los cambios, en `shortcuts.json` de la carpeta de datos)."""

from fastapi.testclient import TestClient

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

H = {TOKEN_HEADER: "t"}


def test_shortcuts_are_saved_validated_and_survive_a_damaged_file(tmp_path):
    data = tmp_path / "data"
    app = create_app(Settings(token="t", data_dir=data), registry=CapabilityRegistry())
    with TestClient(app) as c:
        assert c.get("/api/shortcuts", headers=H).json() == {"overrides": {}}  # de fábrica
        saved = c.put("/api/shortcuts", json={"overrides": {"split": [], "marker": ["M", "S"]}}, headers=H)
        assert saved.status_code == 200 and saved.json()["overrides"] == {"split": [], "marker": ["M", "S"]}
        assert c.get("/api/shortcuts", headers=H).json()["overrides"]["marker"] == ["M", "S"]
        assert (data / "shortcuts.json").is_file() and not (data / "shortcuts.tmp").exists()
        bad = c.put("/api/shortcuts", json={"overrides": {"split": ["A", "B", "C", "D", "E"]}}, headers=H)
        assert bad.status_code == 400 and bad.json()["code"] == "shortcuts.bad"
        assert c.get("/api/shortcuts", headers=H).json()["overrides"]["marker"] == ["M", "S"]  # no se tocó
        (data / "shortcuts.json").write_text("{ roto", encoding="utf-8")
        assert c.get("/api/shortcuts", headers=H).json() == {"overrides": {}}  # dañado: los de fábrica, sin error
