"""La interfaz compilada se sirve desde el servicio: `index.html` siempre se comprueba, para que tras actualizar no se
cargue la interfaz de la versión anterior desde la caché del navegador o de Electron."""

import pytest
from fastapi.testclient import TestClient

from vedit_backend.app import create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.paths import get_paths


@pytest.mark.skipif(
    not (get_paths().root / "app" / "ui" / "dist" / "index.html").is_file(), reason="Falta compilar la interfaz"
)
def test_index_html_is_always_revalidated(tmp_path):
    app = create_app(Settings(token="t", data_dir=tmp_path), registry=CapabilityRegistry())
    with TestClient(app) as c:
        r = c.get("/")
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
        assert r.headers["cache-control"] == "no-cache"
