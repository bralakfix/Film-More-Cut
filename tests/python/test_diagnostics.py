"""Registro automático de fallos, prueba de diagnóstico e informe (Fase 9c): se provocan fallos REALES (archivo que desaparece,
archivo cortado, tarea que revienta, excepción sin controlar) y se comprueba que quedan guardados con su causa y su contexto."""

import json
import subprocess
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vedit_backend import diagnostics as D
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.jobs.queue import JobType
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg

H_ = {TOKEN_HEADER: "secreto-de-prueba"}


# ---- El registro ---------------------------------------------------------------------------------------------------------------


def test_a_failure_is_saved_with_its_cause_context_and_without_secrets(tmp_path):
    log = D.FailureLog(tmp_path, lambda: {"project": {"id": "p1", "name": "Mi video"}, "token": "NO-DEBE-SALIR"})
    e = log.record(
        "ui",
        "Maximum call stack size exceeded",
        context={"route": "Waveform", "Authorization": "Bearer xyz", "n": 986000},
    )
    saved = json.loads((tmp_path / "fallos.jsonl").read_text(encoding="utf-8").strip())
    assert saved["id"] == e["id"] and saved["source"] == "ui" and saved["level"] == "error"
    assert "forma de onda" in saved["cause"] and "pila" in saved["cause"]  # la causa probable, en español
    assert saved["context"]["project"] == {"id": "p1", "name": "Mi video"} and saved["context"]["n"] == 986000
    assert "NO-DEBE-SALIR" not in json.dumps(saved) and "Bearer" not in json.dumps(saved)  # sin secretos
    assert "T" in saved["ts"] and len(saved["id"]) == 12


@pytest.mark.parametrize(
    ("code", "message", "needle"),
    [
        ("media.offline", "No se encuentra el archivo original", "se movió"),
        (None, "MediaError code 4: SRC_NOT_SUPPORTED", "conexiones agotadas"),
        (None, "MediaError code 3 DECODE", "decodificación"),
        ("models.not_installed", "x", "descargar un modelo"),
        ("job.crashed", "x", "error inesperado del programa"),
        (None, "CUDA out of memory", "GPU"),
    ],
)
def test_the_probable_cause_is_explained(code, message, needle):
    assert needle in D.explain(code, message)


def test_an_unknown_failure_has_no_invented_cause():
    assert D.explain("x.y", "algo raro") is None


def test_identical_failures_are_limited_but_the_count_is_kept(tmp_path):
    log = D.FailureLog(tmp_path)
    written = [log.record("ui", "mismo error", code="a") for _ in range(9)]
    assert [w is not None for w in written] == [True] * D.REPEAT_LIMIT + [False] * 4
    assert len(log.recent()) == D.REPEAT_LIMIT
    log.record("ui", "otro error", code="b")  # uno distinto sí se guarda
    assert len(log.recent()) == D.REPEAT_LIMIT + 1


def test_the_log_rotates_lists_newest_first_filters_and_clears(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "MAX_BYTES", 400)
    log = D.FailureLog(tmp_path)
    for i in range(12):
        log.record("backend", f"fallo {i}", code=f"c{i}", level="warning" if i % 2 else "error")
    assert (tmp_path / "fallos.1.jsonl").is_file()  # rotó
    recent = log.recent(100)
    assert recent[0]["message"] == "fallo 11" and len(recent) >= 6  # el más reciente primero
    assert all(e["level"] == "warning" for e in log.recent(100, level="warning"))
    assert len(log.recent(3)) == 3
    assert log.clear() >= 2 and log.recent() == []


def test_one_entry_is_removed_and_the_rest_of_the_log_is_kept(tmp_path, monkeypatch):
    """La autoprueba quita solo su fallo de prueba: el registro del usuario (incluso el ya rotado) se conserva."""
    monkeypatch.setattr(D, "MAX_BYTES", 400)
    log = D.FailureLog(tmp_path)
    for i in range(4):
        log.record("backend", f"fallo real {i}", code=f"r{i}")
    marker = log.record("ui", "Fallo de prueba de la autoprueba", code="selftest.marker")
    for i in range(4, 6):
        log.record("backend", f"fallo real {i}", code=f"r{i}")  # el de prueba queda en un archivo ya rotado
    assert (tmp_path / "fallos.1.jsonl").is_file()
    with (tmp_path / "fallos.jsonl").open("a", encoding="utf-8") as f:
        f.write("{esto no es json" + chr(10))  # una línea dañada no se pierde
    before = {e["id"] for e in log.recent(100)}
    assert marker["id"] in before
    assert log.remove(marker["id"]) is True
    assert {e["id"] for e in log.recent(100)} == before - {marker["id"]}  # el resto, intacto
    assert "{esto no es json" in (tmp_path / "fallos.jsonl").read_text(encoding="utf-8")
    assert log.remove("no-existe") is False


def test_an_exception_is_saved_with_its_stack(tmp_path):
    log = D.FailureLog(tmp_path)
    try:
        raise ValueError("boom")
    except ValueError as exc:
        e = log.record_exception("backend", exc, code="x")
    assert e["message"] == "ValueError: boom" and "test_an_exception_is_saved_with_its_stack" in e["stack"]


# ---- Por la API ---------------------------------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    app = create_app(
        Settings(token="secreto-de-prueba", data_dir=tmp_path, models_dir=tmp_path / "models"),
        registry=CapabilityRegistry(),
    )

    @app.get("/api/_boom")
    def boom():
        raise RuntimeError("fallo inesperado de prueba")

    with TestClient(app, raise_server_exceptions=False) as c:
        c.app_ = app
        yield c


def call(client, method, path, **kw):
    r = client.request(method, path, headers=H_, **kw)
    assert r.status_code == 200, f"{method} {path}: {r.text}"
    return r.json()


def failures(client, **q):
    return call(client, "GET", "/api/diagnostics/failures", params=q)["failures"]


def test_a_handled_error_and_an_unexpected_crash_are_both_recorded(client):
    r = client.post("/api/project/edit", json={"op": "clip.split", "time": 0}, headers=H_)
    assert r.status_code == 409 and r.json()["code"] == "project.none"  # sin proyecto abierto
    assert r.json()["failure_id"]
    boom = client.get("/api/_boom", headers=H_)
    assert boom.status_code == 500 and boom.json()["code"] == "server.crashed" and boom.json()["failure_id"]
    saved = {f["id"]: f for f in failures(client)}
    handled, crash = saved[r.json()["failure_id"]], saved[boom.json()["failure_id"]]
    assert (
        handled["source"] == "backend"
        and handled["code"] == "project.none"
        and handled["context"]["route"].endswith("/api/project/edit")
    )
    assert (
        crash["level"] == "error"
        and "RuntimeError: fallo inesperado de prueba" in crash["message"]
        and "boom" in crash["stack"]
    )
    assert crash["context"]["route"] == "GET /api/_boom" and crash["context"]["app_version"]
    assert "secreto-de-prueba" not in json.dumps(saved)  # el token jamás se guarda


def test_a_job_that_fails_leaves_its_type_params_and_stack(client):
    def explode(ctx, params):
        raise RuntimeError("la tarea reventó")

    ws = client.app_.state.workspace
    ws.queue._types["prueba.revienta"] = JobType(explode)
    call(client, "POST", "/api/projects", json={"name": "Fallos"})
    job = ws.queue.submit(
        "prueba.revienta", {"media": "video.mp4", "document": {"enorme": "x" * 5000}, "n": 3}, label="Tarea de prueba"
    )
    import time

    deadline = time.time() + 30
    while time.time() < deadline and ws.queue.get(job["id"])["status"] not in ("failed", "done"):
        time.sleep(0.1)
    assert ws.queue.get(job["id"])["status"] == "failed"
    entry = next(f for f in failures(client) if f["source"] == "job")
    assert entry["code"] == "job.crashed" and entry["context"]["job"]["type"] == "prueba.revienta"
    assert entry["context"]["params"]["media"] == "video.mp4" and entry["context"]["params"]["n"] == 3
    assert "document" not in entry["context"]["params"]  # sin el documento del proyecto
    assert "la tarea reventó" in entry["stack"] and "error inesperado del programa" in entry["cause"]
    assert entry["context"]["project"]["name"] == "Fallos"  # y en qué proyecto ocurrió


def test_the_interface_can_report_its_failures(client):
    body = {
        "source": "player",
        "message": "MediaError code 4: SRC_NOT_SUPPORTED",
        "context": {"media": "video.mp4", "networkState": 3, "readyState": 0, "videoElements": 8},
    }
    out = call(client, "POST", "/api/diagnostics/failure", json=body)
    assert out["recorded"] and out["id"]
    saved = failures(client)[0]
    assert (
        saved["source"] == "player"
        and saved["context"]["videoElements"] == 8
        and "conexiones agotadas" in saved["cause"]
    )
    assert call(client, "POST", "/api/diagnostics/failure", json={"source": "no-existe", "message": "x"})[
        "recorded"
    ]  # origen raro: se guarda como «ui»
    assert call(client, "DELETE", "/api/diagnostics/failures")["cleared_files"] == 1
    assert failures(client) == []


# ---- La prueba de diagnóstico y el informe ---------------------------------------------------------------------------------------


@pytest.fixture
def two_media(tmp_path):
    """Un video sano, uno que luego desaparece y uno que luego se corta por la mitad (una grabación incompleta)."""
    paths = {}
    for name in ("sano", "desaparece", "cortado"):
        out = tmp_path / f"{name}.mp4"
        subprocess.run(
            [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=160x120:r=30:d=20", "-f", "lavfi", "-i", "sine=f=300:d=20", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)],
            check=True,
        )  # fmt: skip
        paths[name] = out
    return paths


def test_the_selftest_finds_a_missing_file_and_a_cut_recording_and_says_why(client, two_media):
    call(client, "POST", "/api/projects", json={"name": "Prueba"})
    imp = call(client, "POST", "/api/project/media/import", json={"paths": [str(p) for p in two_media.values()]})
    assert not imp["errors"]
    # Importar encola miniaturas y forma de onda, que leen los originales con FFmpeg; Windows no deja borrar un archivo
    # abierto, así que se espera a que terminen (el usuario lo borraría después, no en el mismo instante).
    queue = client.app_.state.workspace.queue
    for job in queue.list():
        queue.wait(job["id"], timeout=120)
    two_media["desaparece"].unlink()
    data = two_media["cortado"].read_bytes()
    two_media["cortado"].write_bytes(data[: len(data) // 3])  # sin el final del archivo

    result = call(client, "POST", "/api/diagnostics/selftest")
    by_id = {c["id"]: c for c in result["checks"]}
    assert result["status"] == "fallo"
    for ok in ("folders", "disk", "ffmpeg", "encode"):
        assert by_id[ok]["status"] in ("ok", "aviso"), by_id[ok]
    assert by_id["ffmpeg"]["status"] == "ok" and by_id["encode"]["status"] == "ok"
    media = {c["name"]: c for c in result["checks"] if c["id"].startswith("media:")}
    assert media["Medio: sano.mp4"]["status"] == "ok" and "decodifica" in media["Medio: sano.mp4"]["detail"]
    gone = media["Medio: desaparece.mp4"]
    assert gone["status"] == "fallo" and "se movió" in gone["cause"]
    cut = media["Medio: cortado.mp4"]
    assert cut["status"] == "fallo" and "dañado o incompleto" in cut["cause"]
    # Cada fallo de la prueba quedó guardado como cualquier otro.
    codes = [f["code"] for f in failures(client) if f["source"] == "selftest"]
    assert codes.count("selftest.media") == 2


def test_the_report_bundles_everything_needed_without_the_project_content(client, two_media, tmp_path):
    call(client, "POST", "/api/projects", json={"name": "Informe"})
    call(client, "POST", "/api/project/media/import", json={"paths": [str(two_media["sano"])]})
    client.get("/api/_boom", headers=H_)  # un fallo para que haya algo que informar
    out = call(client, "POST", "/api/diagnostics/bundle")
    path = Path(out["path"])
    assert path.is_file() and path.parent == tmp_path / "logs" and out["size_bytes"] > 500
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        assert {
            "LEEME.txt",
            "fallos.jsonl",
            "prueba.json",
            "sistema.json",
            "capacidades.json",
            "proyecto.json",
            "tareas-fallidas.json",
        } <= names
        project = json.loads(z.read("proyecto.json"))
        assert project["name"] == "Informe" and project["media"][0]["name"] == "sano.mp4" and "timeline" not in project
        lines = [json.loads(x) for x in z.read("fallos.jsonl").decode().splitlines() if x]
        assert any("fallo inesperado de prueba" in line["message"] for line in lines)
        blob = b"".join(z.read(n) for n in z.namelist())
        assert b"secreto-de-prueba" not in blob  # ni el token ni nada parecido
        assert json.loads(z.read("prueba.json"))["checks"]
        assert "Puede incluir rutas" in z.read("LEEME.txt").decode()


def test_a_failure_in_the_failure_log_never_breaks_the_job_queue(tmp_path):
    def broken_context():
        raise RuntimeError("el contexto falló")

    log = D.FailureLog(tmp_path, broken_context)
    entry = log.record("backend", "x")
    assert entry and entry["context"] == {"contexto": "no disponible"}  # se registra igualmente


def test_the_selftest_helper_reports_an_unexpected_error_as_a_failed_check():
    checks = []
    D._check(checks, "x", "Algo", lambda: (_ for _ in ()).throw(VeditError("a.b", "no")))
    assert checks[0]["status"] == "fallo" and "VeditError" in checks[0]["detail"]


def test_the_api_removes_one_entry_without_emptying_the_log(client):
    keep = call(
        client, "POST", "/api/diagnostics/failure", json={"source": "ui", "message": "fallo del usuario", "code": "x"}
    )
    marker = call(
        client,
        "POST",
        "/api/diagnostics/failure",
        json={"source": "ui", "message": "de prueba", "code": "selftest.marker"},
    )
    assert call(client, "DELETE", f"/api/diagnostics/failures/{marker['id']}") == {"removed": True}
    ids = {f["id"] for f in call(client, "GET", "/api/diagnostics/failures")["failures"]}
    assert keep["id"] in ids and marker["id"] not in ids
