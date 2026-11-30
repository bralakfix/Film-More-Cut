"""Copias automáticas (guardado automático de la barra superior): cuándo se copian, dónde, rotación y ajustes."""

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vedit_backend import autosave as autosave_mod
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.autosave import AutosaveService
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

H = {TOKEN_HEADER: "t"}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token="t", data_dir=tmp_path), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


@pytest.fixture
def ws(client):
    ws = client.app.state.workspace
    ws.autosave.stop()  # sin el hilo: las pruebas mueven el reloj y llaman a tick() a mano
    ws.autosave._clock = Clock()
    return ws


def change(client):
    r = client.post("/api/project/edit", json={"op": "track.add", "kind": "video"}, headers=H)
    assert r.status_code == 200, r.text


def copies(ws) -> list[Path]:
    folder = ws.backups_dir / ws.project.path.stem / "automaticas"
    return sorted(folder.glob("*.vedit")) if folder.is_dir() else []


def test_off_by_default_and_nothing_is_copied(client, ws):
    client.post("/api/projects", json={"name": "Copias"}, headers=H)
    status = client.get("/api/autosave", headers=H).json()
    assert status["enabled"] is False and status["minutes"] == 5 and status["copies"] == 0
    ws.autosave.tick()
    change(client)
    ws.autosave._clock.t += 3600
    assert ws.autosave.tick() is None and copies(ws) == []


def test_copies_after_the_interval_only_when_something_changed(client, ws):
    client.post("/api/projects", json={"name": "Copias"}, headers=H)
    r = client.put("/api/autosave", json={"enabled": True, "minutes": 5}, headers=H)
    assert r.json()["enabled"] is True
    clock = ws.autosave._clock
    assert ws.autosave.tick() is None  # primera vuelta con este proyecto: punto de partida
    change(client)
    clock.t += 299
    assert ws.autosave.tick() is None  # aún no han pasado 5 min
    clock.t += 2
    first = ws.autosave.tick()
    assert first is not None and first.parent.name == "automaticas"
    clock.t += 3600
    assert ws.autosave.tick() is None  # sin cambios desde la copia: no se repite
    change(client)
    assert ws.autosave.tick() is not None  # hubo cambios y ya pasó el intervalo desde la última
    status = client.get("/api/autosave", headers=H).json()
    assert status["copies"] == 2 and status["last_copy"]["path"] == str(copies(ws)[-1])
    # La copia es un proyecto válido con el estado confirmado en ese momento
    with sqlite3.connect(copies(ws)[-1]) as conn:
        version, raw = conn.execute("SELECT version, json FROM document WHERE id=1").fetchone()
    assert version == ws.project.version and len(json.loads(raw)["timeline"]["tracks"]) == 2


def test_rotation_keeps_its_own_copies_and_spares_the_ones_made_on_open(client, ws, tmp_path):
    path = client.post("/api/projects", json={"name": "Rotación"}, headers=H).json()["path"]
    client.post("/api/projects/open", json={"path": path}, headers=H)  # al abrir se hace la copia de siempre
    on_open = sorted((ws.backups_dir / Path(path).stem).glob("*.vedit"))
    assert len(on_open) == 1
    for _ in range(autosave_mod.KEPT + 3):  # seguidas: el nombre no debe repetirse aunque el reloj no avance
        assert client.post("/api/autosave/now", headers=H).status_code == 200
    assert len(copies(ws)) == autosave_mod.KEPT
    assert sorted((ws.backups_dir / Path(path).stem).glob("*.vedit")) == on_open


def test_interval_is_validated_and_settings_persist(client, ws):
    r = client.put("/api/autosave", json={"minutes": 0}, headers=H)
    assert r.status_code == 400 and r.json()["code"] == "autosave.bad_interval"
    client.put("/api/autosave", json={"enabled": True, "minutes": 10}, headers=H)
    fresh = AutosaveService(ws)  # como al reiniciar el programa: se leen de app.db
    assert fresh.enabled() is True and fresh.minutes() == 10


def test_copy_now_needs_an_open_project(client, ws):
    r = client.post("/api/autosave/now", headers=H)
    assert r.status_code >= 400 and r.json()["code"] == "project.none"
