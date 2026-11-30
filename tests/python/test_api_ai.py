"""Edición asistida por IA de punta a punta con Whisper REAL, voz sintética es-MX con muletillas, repeticiones, un
falso arranque y pausas de duración conocida, y la API del backend.

Comprueba contra la verdad conocida del audio: qué se propone quitar, que no se destruye voz que se conserva, que aplicar
es una operación deshacible, que el montaje exportado se transcribe como el texto esperado y que todo funciona sin red.

Requiere los modelos instalados en models\\ y la voz «Microsoft Sabina»; si faltan, las pruebas se omiten."""

import socket
import subprocess
import time
from pathlib import Path

import pytest
import tts
from fastapi.testclient import TestClient
from timeline_helpers import SEC, stream_info

from vedit_ai.asr import engine as asr_engine
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.media import ffmpeg

pytestmark = pytest.mark.integration
H = {TOKEN_HEADER: "t"}
ROOT = Path(__file__).resolve().parents[2]
FRAME_S = 1 / 30


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    models = ROOT / "models"
    if not (models / "whisper" / "whisper-small" / "install.json").is_file():
        pytest.skip("El modelo Whisper small no está instalado")
    data = tmp_path_factory.mktemp("ai")
    app = create_app(Settings(token="t", data_dir=data, models_dir=models), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


@pytest.fixture
def project(client, messy_files):
    client.post("/api/projects", json={"name": "Edición IA"}, headers=H)
    r = client.post("/api/project/media/import", json={"paths": [str(messy_files["mp4"])]}, headers=H).json()
    assert not r["errors"], r["errors"]
    media_id = r["imported"][0]["id"]
    wait(client, types={"media.thumbs", "media.waveform", "media.proxy"})
    edit(client, op="clip.add", media_id=media_id, start=0)
    return media_id


def wait(client, job_id=None, timeout=300, types=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        jobs = client.get("/api/jobs?all=true", headers=H).json()["jobs"]
        if job_id:
            job = next(j for j in jobs if j["id"] == job_id)
            if job["status"] in ("done", "failed", "cancelled"):
                return job
        else:
            sel = [j for j in jobs if not types or j["type"] in types]
            if sel and all(j["status"] in ("done", "failed", "cancelled") for j in sel):
                return sel
        time.sleep(0.3)
    raise TimeoutError


def edit(client, **body):
    r = client.post("/api/project/edit", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def analyze(client, media_id, **body):
    r = client.post("/api/ai/analyze", json={"media_id": media_id, **body}, headers=H)
    assert r.status_code == 200, r.text
    job = wait(client, r.json()["id"])
    assert job["status"] == "done", job["error"]
    assert job["result"]["plan_id"], job["result"]
    return client.get(f"/api/ai/plans/{job['result']['plan_id']}", headers=H).json(), job


def overlap(a, b):
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def spans_of(ops):
    return [(o["source_ref"]["start"] / SEC, o["source_ref"]["end"] / SEC, o) for o in ops]


def clips(client):
    doc = client.get("/api/project", headers=H).json()["document"]
    return sorted(
        (c["timeline_start"], c["duration"], c["source_in"]) for t in doc["timeline"]["tracks"] for c in t["clips"]
    )


def timeline_s(client):
    cs = clips(client)
    return max(s + d for s, d, _ in cs) / SEC


# ---- Detección contra la verdad conocida ------------------------------------------------------------


def test_plan_finds_what_must_go_and_keeps_what_must_stay(client, project, messy_files):
    plan, job = analyze(client, project, options={"use_llm": False})
    truth = messy_files["spans"]
    ops = spans_of(plan["operations"])
    assert plan["media_id"] == project and plan["analysis"]["audio_confirmed"] and plan["analysis"]["asr"]["profile"]

    # Recall: cada fragmento que sobra tiene un cambio de la categoría esperada que lo cubre casi entero
    expected = {"Este,": "filler", "La tabla": "repetition", "Hoy vamos a ver": "false_start", "O sea,": "filler"}
    for s in (t for t in truth if t["kind"] == "x"):
        span = (s["start"], s["end"])
        best = max(ops, key=lambda o: overlap((o[0], o[1]), span))
        assert overlap((best[0], best[1]), span) >= 0.7 * (span[1] - span[0]), f"no se propone quitar «{s['text']}»"
        assert best[2]["category"] == expected[s["text"]], (s["text"], best[2]["category"])
        assert best[2]["confidence"] >= 0.6 and best[2]["origin"] == "ai_suggested"

    # Precisión: ningún cambio destruye voz que se conserva (tolerancia de un fotograma por borde)
    for k in (t for t in truth if t["kind"] == "k"):
        lost = sum(overlap((o[0], o[1]), (k["start"], k["end"])) for o in ops)
        assert lost <= 2 * FRAME_S + 0.02, f"se pierde voz de «{k['text']}»: {lost:.2f} s"

    # Las pausas se acortan dentro de silencios reales, sin quitarlas del todo
    sil = [o for o in ops if o[2]["category"] == "silence"]
    assert sil, "debe proponer recortar pausas"
    for s, e, _op in sil:
        zone = [t for t in truth if t["kind"] == "s" and t["start"] - 0.05 <= s and e <= t["end"] + 0.05]
        assert zone, f"la pausa {s:.2f}–{e:.2f} no cae dentro de un silencio real"
    lead = min(sil, key=lambda o: o[0])
    assert lead[0] == 0 and 1.2 <= lead[1] <= 1.45  # silencio inicial de 1,6 s → queda ~0,25 s
    between = [o for o in sil if o[2]["params"]["kind"] == "pausa"]
    long_pause = max(between, key=lambda o: o[1] - o[0])
    assert (long_pause[1] - long_pause[0]) < 2.2  # nunca se elimina entero un silencio de 2,2 s
    final = next(o for o in sil if o[2]["params"]["kind"] == "final")
    assert final[1] <= messy_files["duration"] and final[0] >= 21.6 + 0.4  # la cola conserva ~0,5 s tras la voz
    assert 6 < plan["analysis"]["summary"]["removed_seconds"] < 11  # ~2,1 s de fragmentos + ~4,5 s de pausas


# ---- Aplicar, deshacer, revisar -----------------------------------------------------------------------


def test_apply_is_one_undoable_operation_and_rejected_changes_stay(client, project, messy_files):
    plan, _ = analyze(client, project, options={"use_llm": False})
    original = client.get("/api/project", headers=H).json()
    before_s = timeline_s(client)
    ops = plan["operations"]
    rejected = next(o["id"] for o in ops if o["category"] == "repetition")
    statuses = {o["id"]: ("rejected" if o["id"] == rejected else "accepted") for o in ops}
    r = client.patch(f"/api/ai/plans/{plan['id']}/status", json={"statuses": statuses}, headers=H)
    assert r.status_code == 200 and r.json()["status_counts"] == {"accepted": len(ops) - 1, "rejected": 1}

    res = client.post(f"/api/ai/plans/{plan['id']}/apply", json={}, headers=H)
    assert res.status_code == 200, res.text
    out = res.json()
    removed = sum(o["source_ref"]["end"] - o["source_ref"]["start"] for o in ops if o["id"] != rejected) / SEC
    assert out["applied"] == len(ops) - 1
    assert abs(out["removed_s"] - removed) <= len(ops) * FRAME_S and abs(before_s - timeline_s(client) - removed) <= 0.5
    # El montaje queda continuo (sin huecos) y la tabla repetida (rechazada) se conserva
    cs = clips(client)
    assert all(a[0] + a[1] == b[0] for a, b in zip(cs, cs[1:], strict=False)), "no debe haber huecos"
    assert any(s <= 9.0 * SEC < s + d or s >= 9.0 * SEC for s, d, _ in cs)
    last = client.get("/api/project/history", headers=H).json()["history"][0]
    assert last["label"].startswith("Aplicar plan de IA") and last["state"] == "applied"
    again = client.post(f"/api/ai/plans/{plan['id']}/apply", json={}, headers=H)
    assert again.status_code == 400 and again.json()["code"] == "plan.applied"

    # Deshacer: una sola operación restaura el documento exacto y el plan queda «revertido» y revisable
    client.post("/api/project/undo", headers=H)
    assert client.get("/api/project", headers=H).json()["document"] == original["document"]
    view = client.get(f"/api/ai/plans/{plan['id']}", headers=H).json()
    assert view["state"] == "reverted" and {o["status"] for o in view["operations"]} == {"accepted", "rejected"}
    client.patch(f"/api/ai/plans/{plan['id']}/status", json={"statuses": {rejected: "accepted"}}, headers=H)
    assert client.get(f"/api/ai/plans/{plan['id']}", headers=H).json()["state"] is None
    listing = client.get("/api/ai/plans", headers=H).json()["plans"]
    assert plan["id"] in {p["id"] for p in listing} and all("operations" not in p for p in listing)


def test_exported_result_reads_as_the_expected_text_without_dead_air(client, project, messy_files):
    plan, _ = analyze(client, project, options={"use_llm": False})
    client.patch(
        f"/api/ai/plans/{plan['id']}/status",
        json={"statuses": {o["id"]: "accepted" for o in plan["operations"]}},
        headers=H,
    )
    r = client.post(
        f"/api/ai/plans/{plan['id']}/review-render", json={}, headers=H
    )  # versión de revisión, sin tocar el proyecto
    assert r.status_code == 200, r.text
    assert timeline_s(client) == pytest.approx(messy_files["duration"], abs=0.1), (
        "renderizar la revisión no cambia el proyecto"
    )
    job = wait(client, r.json()["id"])
    assert job["status"] == "done", job["error"]
    path = Path(job["result"]["path"])
    removed = plan["analysis"]["summary"]["removed_seconds"]
    info = next(s for s in stream_info(path)["streams"] if s["codec_type"] == "video")
    assert float(info["duration"]) == pytest.approx(messy_files["duration"] - removed, abs=0.35)

    # Lo que se oye es el texto esperado (sin muletillas, repeticiones ni falso arranque)
    res = asr_engine.transcribe(
        model_dir=ROOT / "models" / "whisper" / "whisper-small",
        ffmpeg=ffmpeg.find_ffmpeg().ffmpeg,
        media_path=path,
        temp_dir=ROOT / "temp",
        profile="es-MX",
        device="cuda",
    )
    heard = " ".join(s["text"] for s in res["segments"])
    wer = tts.wer(messy_files["kept_text"], heard)
    assert wer <= 0.10, f"WER {wer:.3f}\nesperado: {messy_files['kept_text']}\noído: {heard}"
    # Ya no queda aire muerto: ninguna pausa del resultado supera 1 s
    err = subprocess.run(
        [
            str(ffmpeg.find_ffmpeg().ffmpeg),
            "-hide_banner",
            "-i",
            str(path),
            "-af",
            "silencedetect=noise=-35dB:d=1.0",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    ).stderr
    assert "silence_start" not in err.replace("silence_start: 0", ""), err[-300:]


def test_apply_requires_the_media_on_the_timeline(client, project):
    plan, _ = analyze(client, project, options={"use_llm": False})
    clip = clips(client)
    doc = client.get("/api/project", headers=H).json()["document"]
    ids = [c["id"] for t in doc["timeline"]["tracks"] for c in t["clips"]]
    edit(client, op="clip.delete", clip_ids=ids)
    client.patch(
        f"/api/ai/plans/{plan['id']}/status",
        json={"statuses": {o["id"]: "accepted" for o in plan["operations"]}},
        headers=H,
    )
    r = client.post(f"/api/ai/plans/{plan['id']}/apply", json={}, headers=H)
    assert r.status_code == 400 and r.json()["code"] == "plan.not_on_timeline" and clip
    assert client.post(f"/api/ai/plans/{plan['id']}/apply", json={"op_ids": ["nope"]}, headers=H).status_code == 400
    assert client.get("/api/ai/plans/zzz", headers=H).status_code == 400
    assert (
        client.post("/api/ai/analyze", json={"media_id": project, "options": {"preset": "loco"}}, headers=H).status_code
        == 400
    )


# ---- Sin red --------------------------------------------------------------------------------------


def test_whole_pipeline_works_with_the_network_blocked(client, project, monkeypatch, messy_files):
    attempts = []
    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in ("127.0.0.1", "::1", "localhost"):
            attempts.append(address)
            raise OSError("red bloqueada por la prueba")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket.socket, "connect_ex", lambda self, address: 10051)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    plan, _ = analyze(client, project, options={"use_llm": False})
    ids = [o["id"] for o in plan["operations"]]
    out = client.post(f"/api/ai/plans/{plan['id']}/apply", json={"op_ids": ids}, headers=H)
    assert out.status_code == 200 and attempts == [], attempts
    client.post("/api/project/undo", headers=H)


# ---- Modelo de lenguaje -------------------------------------------------------------------------------


def llm_installed():
    return (ROOT / "models" / "llm" / "qwen3-8b-q4km" / "install.json").is_file() and (
        ROOT / "models" / "runtime" / "llama-cpp-b11641-cuda12" / "install.json"
    ).is_file()


def gpu_used_mb():
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True
    ).stdout
    return int(out.strip().splitlines()[0])


@pytest.mark.skipif(not llm_installed(), reason="El modelo de lenguaje y llama.cpp no están instalados")
def test_language_model_second_opinion_summary_and_vram_release(client, project):
    status = client.get("/api/ai/status", headers=H).json()
    assert status["llm"] == {"runtime": True, "model": "qwen3-8b-q4km", "ready": True}
    base = gpu_used_mb()
    plan, job = analyze(client, project, options={"use_llm": True}, insights=True)
    llm = plan["analysis"]["llm"]
    assert llm["asked"] >= 2 and llm["applied"] == llm["asked"] and llm["completion_tokens"] > 0
    assert llm["model_id"] == "qwen3-8b-q4km" and llm["tokens_per_s"] > 1
    asked = [o for o in plan["operations"] if "llm" in o["params"]]
    assert len(asked) == llm["asked"]
    for o in asked:
        d = o["params"]["llm"]
        assert isinstance(d["remove"], bool) and 0 <= d["confidence"] <= 1 and d["reason"]
        p = d["confidence"] if d["remove"] else 1 - d["confidence"]
        w = d["weight"]
        assert o["confidence"] == pytest.approx((1 - w) * d["heuristic_confidence"] + w * p, abs=0.01)
    ins = plan["insights"]
    assert ins["summary"] and len(ins["titles"]) == 3 and ins["topics"]
    assert all(t["start"] < t["end"] for t in ins["topics"])
    # El servidor se detuvo y la VRAM volvió a su nivel: Whisper puede usar la GPU de nuevo
    time.sleep(2)
    assert gpu_used_mb() <= base + 300, f"VRAM sin liberar: {gpu_used_mb()} MB (antes {base} MB)"
    tasks = subprocess.run(["tasklist", "/FI", "IMAGENAME eq llama-server.exe"], capture_output=True, text=True).stdout
    assert "llama-server.exe" not in tasks
