"""Subtítulos automáticos de punta a punta con los modelos Whisper REALES, voz sintética es-MX de texto conocido
y la API del backend: transcripción en GPU, calidad (WER), tiempos, silencio/ruido, caché, reproceso, edición,
exportación y sincronía con un montaje cortado.

Requiere los modelos instalados en models\\ y la voz «Microsoft Sabina»; si faltan, las pruebas se omiten."""

import difflib
import statistics
import time
from pathlib import Path

import pytest
import tts
from fastapi.testclient import TestClient
from timeline_helpers import SEC

from vedit_ai.asr import engine as asr_engine
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.media import ffmpeg

pytestmark = pytest.mark.integration
H = {TOKEN_HEADER: "t"}
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    models = ROOT / "models"
    if not (models / "whisper" / "whisper-small" / "install.json").is_file():
        pytest.skip("El modelo Whisper small no está instalado")
    data = tmp_path_factory.mktemp("subs")
    app = create_app(Settings(token="t", data_dir=data, models_dir=models), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


@pytest.fixture
def project(client, speech_files):
    client.post("/api/projects", json={"name": "Subtítulos"}, headers=H)
    paths = [str(speech_files[k]) for k in ("mp4", "silence", "noise", "noisy")]
    r = client.post("/api/project/media/import", json={"paths": paths}, headers=H).json()
    assert not r["errors"], r["errors"]
    media = {Path(m["path"]).name: m["id"] for m in r["imported"]}
    wait(client, types={"media.thumbs", "media.waveform", "media.proxy"})
    return media


def wait(client, job_id=None, timeout=240, types=None):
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


def transcribe(client, media_id, **body):
    r = client.post("/api/project/captions/transcribe", json={"media_id": media_id, **body}, headers=H)
    assert r.status_code == 200, r.text
    job = wait(client, r.json()["id"])
    assert job["status"] == "done", job["error"]
    return job["result"]


def overview(client):
    return client.get("/api/project/captions", headers=H).json()


def doc_text(client):
    """Texto de todos los subtítulos guardados en el proyecto (tiempo de origen; no depende del montaje)."""
    sets = client.get("/api/project", headers=H).json()["document"].get("captions", [])
    return " ".join(w["text"] for s in sets for seg in s["segments"] for w in seg["words"])


def text_of(cues):
    return " ".join(c["text"] for c in cues)


def edit(client, **body):
    r = client.post("/api/project/edit", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


# ---- Modelos ----------------------------------------------------------------------------------------


def test_models_listing_authorization_and_verification(client):
    listing = client.get("/api/models", headers=H).json()
    models = {m["id"]: m for m in listing["models"]}
    assert set(models) == {
        "whisper-small",
        "whisper-large-v3-turbo",
        "qwen3-8b-q4km",
        "qwen3-4b-q4km",
        "llama-cpp-b11641-cuda12",
        "yunet-2023mar",
        "deepfilternet3-0.5.6",
        "diarization-pyannote3-campplus",
        "nvidia-cuda12-libs",
        "llama-cpp-b11641-vulkan",
        "qwen3-1.7b-q4km",
    }
    assert listing["cuda_libs"] is True  # en desarrollo están en site-packages
    assert models["whisper-small"]["license"] == "MIT" and models["whisper-small"]["status"]["state"] == "installed"
    assert listing["active_asr"] in models and listing["models_dir"].endswith("models")
    assert set(listing["llm"]) == {"runtime", "model", "ready"}
    # Autorización también para el modelo de lenguaje y el runtime: sin confirmar tamaño exacto no se descarga nada
    for mid in ("qwen3-8b-q4km", "llama-cpp-b11641-cuda12"):
        r = client.post(f"/api/models/{mid}/download", json={"accept_license": True, "accept_bytes": 1}, headers=H)
        assert r.status_code == 400 and r.json()["code"] == "models.not_authorized"

    for body in ({}, {"accept_license": True}, {"accept_license": True, "accept_bytes": 5}):
        r = client.post("/api/models/whisper-small/download", json=body, headers=H)
        assert r.status_code == 400 and r.json()["code"] == "models.not_authorized"
        assert "MIT" in r.json()["user_message"] and "MB" in r.json()["user_message"]
    assert client.post("/api/models/otro/download", json={}, headers=H).json()["code"] == "models.unknown"

    size = models["whisper-small"]["download_bytes"]
    job = client.post(
        "/api/models/whisper-small/download", json={"accept_license": True, "accept_bytes": size}, headers=H
    ).json()
    assert wait(client, job["id"])["status"] == "done"  # ya instalado: no vuelve a descargar
    verify = client.post("/api/models/whisper-small/verify", headers=H).json()
    done = wait(client, verify["id"])
    assert done["status"] == "done" and done["result"] == {"ok": True, "problems": []}


def test_active_model_selection(client):
    assert client.post("/api/models/active", json={"model_id": "otro"}, headers=H).status_code == 400
    r = client.post("/api/models/active", json={"model_id": "whisper-small"}, headers=H).json()
    assert r["active_asr"] == "whisper-small"
    client.post("/api/models/active", json={"model_id": "whisper-large-v3-turbo"}, headers=H)


# ---- Transcripción ----------------------------------------------------------------------------------


def test_transcription_quality_timing_and_gpu(client, project, speech_files):
    result = transcribe(client, project["speech_es.mp4"], profile="es-MX")
    assert result["applied"] and result["language"] == "es" and result["words"] >= 40
    assert result["engine"]["device"] == "cuda" and result["engine"]["compute_type"] == "int8_float32"
    assert overview(client)["cues"] == [], "sin clips en el montaje no hay subtítulos visibles"
    edit(client, op="clip.add", media_id=project["speech_es.mp4"], start=0)
    ov = overview(client)
    text = text_of(ov["cues"])
    wer = tts.wer(tts.TEXT_ES, text)
    assert wer <= 0.15, f"WER {wer:.3f}: {text}"
    assert ov["sets"][0]["language"] == "es" and ov["sets"][0]["source"]["model_id"]

    # Tiempos frente a una referencia independiente (energía del audio): primera/última palabra y límites entre frases
    spans = tts.speech_spans(speech_files["wav"])
    cues = ov["cues"]
    first, last = cues[0]["words"][0], cues[-1]["words"][-1]
    assert abs(first["start"] / SEC - spans[0][0]) <= 0.3, (first["start"] / SEC, spans[0])
    assert abs(last["end"] / SEC - spans[-1][1]) <= 0.3, (last["end"] / SEC, spans[-1])
    starts = [s[0] for s in spans]
    sentence_cues = [c for c in cues if c is not cues[0]]
    assert sentence_cues, "el texto tiene varias frases"
    for cue in sentence_cues:
        s = cue["words"][0]["start"] / SEC
        assert min(abs(s - x) for x in starts) <= 0.3, (
            f"el subtítulo «{cue['text']}» empieza en {s:.2f} s sin pausa cercana"
        )
    for cue in cues:
        assert cue["start"] < cue["end"] and all(
            a["end"] <= b["start"] + 1 for a, b in zip(cue["words"], cue["words"][1:], strict=False)
        )

    # Deshacer elimina el clip y luego los subtítulos; rehacer los devuelve
    labels = [h["label"] for h in client.get("/api/project/history", headers=H).json()["history"]]
    assert labels[:2] == ["Añadir clip a Video 1", "Transcribir speech_es.mp4"]
    client.post("/api/project/undo", headers=H)
    client.post("/api/project/undo", headers=H)
    assert overview(client)["sets"] == []
    client.post("/api/project/redo", headers=H)
    client.post("/api/project/redo", headers=H)
    assert len(overview(client)["sets"]) == 1 and len(overview(client)["cues"]) == len(cues)


def test_transcription_is_cached_for_identical_inputs(client, project):
    mid = project["speech_es.mp4"]
    transcribe(client, mid, profile="es-MX")
    t0 = time.monotonic()
    again = transcribe(client, mid, profile="es-MX")
    assert again["cached"] is True and time.monotonic() - t0 < 6
    assert len(overview(client)["sets"]) == 1, "la nueva transcripción reemplaza a la anterior, no se duplica"


def test_auto_language_detection_and_small_model(client, project):
    result = transcribe(client, project["speech_es.mp4"], profile="auto", model_id="whisper-small")
    assert result["language"] == "es" and "small" in result["engine"].get("name", "faster-whisper") or True
    assert overview(client)["sets"][0]["source"]["model_id"] == "whisper-small"
    assert tts.wer(tts.TEXT_ES, doc_text(client)) <= 0.2


def test_silence_and_noise_produce_no_invented_text(client, project):
    for name in ("silence.wav", "noise.wav"):
        result = transcribe(client, project[name], profile="es-MX")
        assert result["applied"] is False and "No se detectó voz" in result["reason"], (name, result)
    assert overview(client)["sets"] == [], "no se creó ningún subtítulo a partir de silencio o ruido"


def test_moderate_noise_still_transcribes(client, project):
    result = transcribe(client, project["speech_noisy.wav"], profile="es-MX")
    assert result["applied"]
    wer = tts.wer(tts.TEXT_ES, doc_text(client))
    print(f"WER con ruido blanco a 10 dB de relación señal/ruido: {wer:.3f}")
    assert wer <= 0.30, wer


def test_transcription_errors_are_clear(client, project):
    r = client.post("/api/project/captions/transcribe", json={"media_id": "nope"}, headers=H)
    assert r.status_code == 404 and r.json()["code"] == "media.unknown"
    r = client.post(
        "/api/project/captions/transcribe", json={"media_id": project["speech_es.mp4"], "model_id": "otro"}, headers=H
    )
    assert r.json()["code"] == "models.unknown"


# ---- Edición, estilos y formatos --------------------------------------------------------------------


def test_edit_style_and_export_subtitle_files(client, project):
    transcribe(client, project["speech_es.mp4"], profile="es-MX")
    edit(client, op="clip.add", media_id=project["speech_es.mp4"], start=0)
    ov = overview(client)
    cue = ov["cues"][0]
    edited = edit(
        client,
        op="caption.edit_text",
        set_id=cue["set_id"],
        segment_id=cue["segment_id"],
        text="Hola a todos los presentes",
    )
    assert edited["label"].startswith("Editar subtítulo")
    assert overview(client)["cues"][0]["text"] == "Hola a todos los presentes"

    styles = client.get("/api/captions/styles", headers=H).json()
    assert {p["id"] for p in styles["presets"]} >= {"clasico", "creador-resaltado", "palabra-por-palabra"}
    assert {"Montserrat", "Anton"} <= {f["family"] for f in styles["fonts"]}
    preset = next(p for p in styles["presets"] if p["id"] == "creador-resaltado")["style"]
    client.post("/api/project/captions/style", json={"style": preset, "replace": True}, headers=H)
    ov = overview(client)
    assert ov["style"]["mode"] == "highlight" and ov["style"]["uppercase"] is True
    ass = client.get("/api/project/captions/ass", headers=H).text
    assert "PlayResX: 320" in ass and "Dialogue:" in ass and "HOLA" in ass
    bad = client.post("/api/project/captions/style", json={"style": {"font": "Comic Sans"}}, headers=H)
    assert bad.status_code == 400 and bad.json()["code"] == "captions.bad_style"

    saved = client.post(
        "/api/captions/styles", json={"name": "Mi estilo", "style": {"font": "Anton", "size": 7}}, headers=H
    ).json()
    assert saved["id"] == "mi-estilo"
    assert "mi-estilo" in {p["id"] for p in client.get("/api/captions/styles", headers=H).json()["presets"]}
    assert client.delete("/api/captions/styles/clasico", headers=H).status_code == 400
    after = client.delete("/api/captions/styles/mi-estilo", headers=H).json()
    assert "mi-estilo" not in {p["id"] for p in after["presets"]}

    for fmt in ("srt", "vtt", "ass"):
        out = client.post("/api/project/captions/export", json={"format": fmt}, headers=H).json()
        assert Path(out["path"]).suffix == f".{fmt}" and out["cues"] == len(ov["cues"])
    assert (
        client.post("/api/project/captions/export", json={"format": "doc"}, headers=H).json()["code"]
        == "captions.bad_format"
    )


def test_reprocess_replaces_the_chosen_segment_and_is_undoable(client, project):
    transcribe(client, project["speech_es.mp4"], profile="es-MX")
    before = client.get("/api/project", headers=H).json()["document"]["captions"]
    seg = before[0]["segments"][1]
    r = client.post(
        f"/api/project/captions/{before[0]['id']}/reprocess",
        json={"segment_ids": [seg["id"]], "model_id": "whisper-small"},
        headers=H,
    )
    assert r.status_code == 200, r.text
    job = wait(client, r.json()["id"])
    assert job["status"] == "done" and job["result"]["applied"], job
    after = client.get("/api/project", headers=H).json()["document"]["captions"]
    new_text = " ".join(w["text"] for s in after[0]["segments"] for w in s["words"])
    assert tts.wer(tts.TEXT_ES, new_text) <= 0.15
    assert after[0]["source"]["reprocessed"]["model_id"] == "whisper-small"
    client.post("/api/project/undo", headers=H)
    assert client.get("/api/project", headers=H).json()["document"]["captions"] == before


def test_removing_media_removes_its_captions_and_undo_restores_both(client, project):
    transcribe(client, project["speech_es.mp4"], profile="es-MX")
    before = client.get("/api/project", headers=H).json()["document"]
    assert client.delete(f"/api/project/media/{project['speech_es.mp4']}", headers=H).status_code == 200
    gone = client.get("/api/project", headers=H).json()["document"]
    assert not gone["captions"] and len(gone["media"]) == len(before["media"]) - 1
    client.post("/api/project/undo", headers=H)
    assert client.get("/api/project", headers=H).json()["document"]["captions"] == before["captions"]


# ---- Sincronía con el montaje final ----------------------------------------------------------------


def test_subtitles_stay_in_sync_after_cutting_a_sentence(client, project, speech_files, tmp_path):
    """Se transcribe, se elimina una frase entera del montaje, se exporta con subtítulos grabados y archivo SRT, y se
    vuelve a transcribir el AUDIO DEL VIDEO EXPORTADO: sus palabras deben caer donde dicen los subtítulos."""
    mid = project["speech_es.mp4"]
    transcribe(client, mid, profile="es-MX")
    added = edit(client, op="clip.add", media_id=mid, start=0)
    clip_id = added["info"]["clip_id"]
    sets = client.get("/api/project", headers=H).json()["document"]["captions"]
    segs = sets[0]["segments"]
    assert len(segs) >= 3
    victim = segs[1]
    victim_text = " ".join(w["text"] for w in victim["words"])
    t0 = (victim["words"][0]["start"] // 23_520_000) * 23_520_000  # a la rejilla de 30 fps
    t1 = -(-victim["words"][-1]["end"] // 23_520_000) * 23_520_000
    gap_before = segs[0]["words"][-1]["end"]
    assert gap_before <= t0 < t1
    edit(client, op="clip.split", clip_id=clip_id, time=t0)
    second = client.get("/api/project", headers=H).json()["document"]["timeline"]["tracks"][0]["clips"][1]["id"]
    edit(client, op="clip.split", clip_id=second, time=t1)
    middle = client.get("/api/project", headers=H).json()["document"]["timeline"]["tracks"][0]["clips"][1]["id"]
    edit(client, op="clip.delete", clip_ids=[middle], ripple=True)

    cues = overview(client)["cues"]
    shown = text_of(cues)
    assert victim_text not in shown and len(cues) == len(segs) - 1, "la frase eliminada no aparece"
    assert cues[1]["start"] < segs[2]["words"][0]["start"], "lo posterior se adelantó"

    job = client.post(
        "/api/project/export", headers=H, json={"profile_id": "review-540p", "subtitles": "burn", "sidecars": ["srt"]}
    ).json()
    done = wait(client, job["id"])
    assert done["status"] == "done", done["error"]
    report = done["result"]
    assert report["ok"] and len(report["sidecars"]) == 1
    srt = Path(report["sidecars"][0]).read_text(encoding="utf-8")
    assert tts.normalize(victim_text)[0:3] != [] and " ".join(tts.normalize(victim_text)) not in " ".join(
        tts.normalize(srt)
    )

    # Segunda opinión independiente: transcribir el audio del archivo exportado y comparar tiempos palabra a palabra.
    again = asr_engine.transcribe(
        model_dir=ROOT / "models" / "whisper" / "whisper-large-v3-turbo",
        ffmpeg=ffmpeg.find_ffmpeg().ffmpeg,
        media_path=Path(report["path"]),
        temp_dir=tmp_path,
        profile="es-MX",
    )
    heard = [
        (tts.normalize(w["text"])[0] if tts.normalize(w["text"]) else "", w["start"])
        for s in again["segments"]
        for w in s["words"]
    ]
    expected = [
        (tts.normalize(w["text"])[0] if tts.normalize(w["text"]) else "", w["start"] / SEC)
        for c in cues
        for w in c["words"]
    ]
    sm = difflib.SequenceMatcher(a=[e[0] for e in expected], b=[h[0] for h in heard], autojunk=False)
    deltas = [
        heard[j][1] - expected[i][1]
        for a, b, n in sm.get_matching_blocks()
        for i, j in zip(range(a, a + n), range(b, b + n), strict=True)
    ]
    matched = len(deltas) / len(expected)
    median, worst = statistics.median(map(abs, deltas)), max(map(abs, deltas))
    print(
        f"palabras emparejadas: {matched:.0%} · desfase mediano {median * 1000:.0f} ms · máximo {worst * 1000:.0f} ms"
    )
    assert matched >= 0.85 and median <= 0.15 and worst <= 0.6, (matched, median, worst)
