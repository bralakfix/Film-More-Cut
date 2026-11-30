"""Arranca el backend real (uvicorn en un subproceso), como hace Electron, y prueba HTTP y WebSocket.

Las pruebas con TestClient no pasan por uvicorn; esta sí, y detecta fallos como la ausencia
de una librería WebSocket en el servidor real.
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

pytestmark = pytest.mark.integration
TOKEN = "proceso-real"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server(tmp_path):
    port = _free_port()
    env = {**os.environ, "VEDIT_TOKEN": TOKEN, "VEDIT_DATA_DIR": str(tmp_path)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "vedit_backend", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            req = urllib.request.Request(f"{base}/api/health", headers={"X-Vedit-Token": TOKEN})
            urllib.request.urlopen(req, timeout=1)
            break
        except OSError:
            time.sleep(0.2)
    else:
        proc.kill()
        pytest.fail("El backend no arrancó")
    yield port
    proc.kill()
    proc.wait()


def test_websocket_events_over_real_server(server):
    with connect(f"ws://127.0.0.1:{server}/api/events?token={TOKEN}", open_timeout=5) as ws:
        assert json.loads(ws.recv(timeout=5)) == {"type": "hello"}
        req = urllib.request.Request(
            f"http://127.0.0.1:{server}/api/projects",
            method="POST",
            data=json.dumps({"name": "WS real"}).encode(),
            headers={"X-Vedit-Token": TOKEN, "Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=5)


def test_websocket_rejects_bad_token(server):
    url = f"ws://127.0.0.1:{server}/api/events?token=malo"
    with pytest.raises((InvalidStatus, ConnectionClosed)), connect(url, open_timeout=5) as ws:
        ws.recv(timeout=5)
