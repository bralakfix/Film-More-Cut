"""Tutorial de bienvenida (etapa 10 del plan A–H): la marca de «ya visto» vive en los ajustes del servicio."""

from fastapi.testclient import TestClient

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

H = {TOKEN_HEADER: "t"}


def _client(data_dir):
    app = create_app(Settings(token="t", data_dir=data_dir, models_dir=data_dir / "models"), registry=CapabilityRegistry())
    return TestClient(app)


def test_el_tutorial_se_ve_una_vez_y_la_marca_sobrevive_a_reiniciar(tmp_path):
    with _client(tmp_path) as c:
        assert c.get("/api/ui/welcome", headers=H).json() == {"seen": False}
        assert c.put("/api/ui/welcome", headers=H, json={"seen": True}).json() == {"seen": True}
    with _client(tmp_path) as c:  # otro arranque del servicio con la misma carpeta de datos
        assert c.get("/api/ui/welcome", headers=H).json() == {"seen": True}
        c.put("/api/ui/welcome", headers=H, json={"seen": False})
        assert c.get("/api/ui/welcome", headers=H).json() == {"seen": False}


def test_valor_no_valido(tmp_path):
    with _client(tmp_path) as c:
        r = c.put("/api/ui/welcome", headers=H, json={"seen": "si"})
        assert r.status_code == 400 and r.json()["code"] == "ui.bad_value"
