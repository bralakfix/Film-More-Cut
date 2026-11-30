"""Fase 9b · diarización de hablantes REAL (sherpa-onnx + pyannote 3.0 + CAM++) con una conversación de voces sintéticas de Windows
(Sabina, David y Zira) cuyos turnos tienen tiempos CONOCIDOS, y el etiquetado de subtítulos por la API.
Requiere el modelo de diarización instalado en models\\diarization; si falta, las pruebas se omiten."""

import itertools
import subprocess
import time
import zlib
from pathlib import Path

import numpy as np
import pytest
import tts
from fastapi.testclient import TestClient

from vedit_ai import diarization
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.diarization_service import DiarizationService
from vedit_backend.settings import Settings
from vedit_core import timebase as tb
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "models" / "diarization" / "diarization-pyannote3-campplus"
needs_model = pytest.mark.skipif(
    not (MODEL / diarization.sherpa.SEGMENTATION).is_file(), reason="El modelo de diarización no está instalado"
)
H_ = {TOKEN_HEADER: "t"}
F = tb.FLICKS_PER_SECOND
SABINA, DAVID, ZIRA = "Microsoft Sabina Desktop", "Microsoft David Desktop", "Microsoft Zira Desktop"
LINES = [
    (SABINA, "Hola, bienvenidos a este tutorial sobre bases de datos."),
    (DAVID, "Hello, thanks for having me today on the show."),
    (SABINA, "Primero, una tabla guarda registros organizados en filas y columnas."),
    (ZIRA, "Yes, and then a query looks for the data that we need."),
    (DAVID, "Finally we review the results and save the work."),
    (SABINA, "Muchas gracias por ver este video, hasta pronto."),
]
GAP = 0.5


def build_conversation(d: Path, lines=LINES):
    """Audio 16 kHz de la conversación y su verdad: [(inicio, fin, voz)] en segundos."""
    parts, truth, t = [], [], 0.0
    for voice, text in lines:
        wav = d / f"line-{zlib.crc32((voice + text).encode())}.wav"  # un archivo por (voz, texto)
        if not wav.exists():
            tts.speak(text, wav, voice=voice)
        x, sr = tts._read_wav(wav)
        if sr != 16000:
            x = np.interp(np.linspace(0, len(x) - 1, int(len(x) * 16000 / sr)), np.arange(len(x)), x)
        loud = np.flatnonzero(np.abs(x) > 0.01)
        x = x[loud[0] : loud[-1] + 1]
        truth.append((t, t + len(x) / 16000, voice))
        parts += [x, np.zeros(int(GAP * 16000))]
        t += len(x) / 16000 + GAP
    return np.concatenate(parts).astype(np.float32), truth


@pytest.fixture(scope="module")
def conversation(tmp_path_factory):
    d = tmp_path_factory.mktemp("p9bdia")
    audio, truth = build_conversation(d)
    wav = tts._write_wav(d / "conversation.wav", audio, 16000)
    mp4 = d / "conversation.mp4"
    subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x202020:s=320x240:r=30", "-i", str(wav),
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(mp4)],
        check=True,
    )  # fmt: skip
    return {"audio": audio, "truth": truth, "wav": wav, "mp4": mp4, "dir": d}


def accuracy(turns, truth):
    """Fracción del tiempo de habla verdadero asignada al hablante correcto, con la mejor correspondencia entre etiquetas."""
    voices = sorted({v for *_, v in truth})
    labels = sorted({t.speaker for t in turns})
    grid = np.arange(0, truth[-1][1], 0.05)

    def at(t):
        return next((s for a, b, s in ((x.start, x.end, x.speaker) for x in turns) if a <= t <= b), None)

    def true_at(t):
        return next((v for a, b, v in truth if a <= t <= b), None)

    inside = [t for t in grid if true_at(t) is not None]
    best = 0.0
    for perm in itertools.permutations(labels, min(len(labels), len(voices))):
        mapping = dict(zip(voices, perm, strict=False))
        ok = sum(1 for t in inside if at(t) == mapping.get(true_at(t)))
        best = max(best, ok / len(inside))
    return best


# ---- Piezas sin modelo -----------------------------------------------------------------------------------------------------------------


def test_merge_joins_same_speaker_turns_across_short_gaps_only():
    T = diarization.Turn
    turns = [T(0, 1, 0), T(1.2, 2, 0), T(2.1, 3, 1), T(3.2, 4, 0), T(5.0, 6, 0)]
    merged = diarization.merge(turns)
    assert [(t.start, t.end, t.speaker) for t in merged] == [(0, 2, 0), (2.1, 3, 1), (3.2, 4, 0), (5.0, 6, 0)]


def test_speakers_are_numbered_by_talking_time():
    T = diarization.Turn
    out = diarization.relabel_by_talk_time([T(0, 1, 5), T(1, 5, 2), T(5, 6, 5)])
    assert [t.speaker for t in out] == [1, 0, 1]  # quien más habla es el 0


def test_tiny_speakers_are_not_people_unless_nothing_else_is_left():
    """Hallado con un video real: sin número de personas, el agrupamiento partía una voz en 274 «hablantes» minúsculos."""
    T = diarization.Turn
    turns = [T(0, 100, 0), T(100, 160, 1), *[T(200 + i * 2, 201 + i * 2, 10 + i) for i in range(20)]]
    pruned = diarization.prune_minor(turns)
    assert {t.speaker for t in pruned} == {0, 1} and len(pruned) == 2  # los 20 restos de 1 s (11 % entre todos) se van
    only_small = [T(0, 1, 3), T(2, 3, 4), T(4, 5, 5)]
    assert {t.speaker for t in diarization.prune_minor(only_small, 0.5)} == {0}  # si ninguno llega, queda el mayor
    assert diarization.prune_minor([]) == []


def test_labelling_words_uses_the_turn_that_contains_them_or_a_close_one():
    data = {
        "speakers": [{"id": 0, "label": "Ana"}, {"id": 1, "label": "Luis"}],
        "turns": [{"start": 0.0, "end": 2.0, "speaker": 0}, {"start": 3.0, "end": 5.0, "speaker": 1}],
    }

    def w(a, b, i):
        return {"id": f"w{i}", "text": "x", "start": int(a * F), "end": int(b * F)}

    cset = {
        "id": "c",
        "media_id": "m",
        "segments": [{"id": "s", "words": [w(0.5, 0.9, 1), w(2.1, 2.3, 2), w(2.5, 2.6, 3), w(3.5, 4, 4)]}],
    }
    new, tagged, missed = DiarizationService.label_words(cset, data)
    assert [x.get("speaker") for x in new["segments"][0]["words"]] == ["Ana", "Ana", None, "Luis"]
    assert (tagged, missed) == (3, 1)
    assert "speaker" not in cset["segments"][0]["words"][0]  # el original no se toca


# ---- Con el modelo real -------------------------------------------------------------------------------------------------------------------


@needs_model
def test_three_voices_are_separated_with_correct_turns(conversation):
    t0 = time.perf_counter()
    turns = diarization.diarize(MODEL, conversation["audio"])
    elapsed = time.perf_counter() - t0
    truth = conversation["truth"]
    assert len({t.speaker for t in turns}) == 3
    assert accuracy(turns, truth) > 0.95
    assert len(turns) == len(truth)  # un turno por intervención
    for (a, b, _v), t in zip(truth, turns, strict=True):
        assert abs(t.start - a) < 0.35 and abs(t.end - b) < 0.35, ((a, b), (t.start, t.end))
    assert elapsed < len(conversation["audio"]) / 16000  # más rápido que el tiempo real


@needs_model
def test_a_given_number_of_people_is_respected(conversation):
    d = conversation["dir"]
    audio, truth = build_conversation(d, [LINES[0], LINES[1], LINES[2], LINES[4]])  # solo Sabina y David
    assert len({t.speaker for t in diarization.diarize(MODEL, audio, num_speakers=2)}) == 2
    assert {t.speaker for t in diarization.diarize(MODEL, audio, num_speakers=1)} == {0}
    assert accuracy(diarization.diarize(MODEL, audio, num_speakers=2), truth) > 0.95


@needs_model
def test_bad_arguments_and_a_missing_model_are_refused(conversation, tmp_path):
    audio = conversation["audio"]
    for kwargs, code in (
        ({"num_speakers": 0}, "diarization.bad_speakers"),
        ({"num_speakers": 99}, "diarization.bad_speakers"),
        ({"threshold": 0.01}, "diarization.bad_threshold"),
    ):
        with pytest.raises(VeditError) as exc:
            diarization.diarize(MODEL, audio, **kwargs)
        assert exc.value.code == code
    with pytest.raises(VeditError) as exc:
        diarization.diarize(MODEL, audio[:1000])
    assert exc.value.code == "diarization.too_short"
    with pytest.raises(VeditError) as exc:
        diarization.diarize(tmp_path, audio)
    assert exc.value.code == "models.not_installed"


@needs_model
def test_cancelling_stops_the_analysis(conversation):
    class Stop(Exception):
        pass

    def check():
        raise Stop

    with pytest.raises(Stop):
        diarization.diarize(MODEL, conversation["audio"], check=check)


# ---- Por la API ---------------------------------------------------------------------------------------------------------------------------


def call(client, method, path, **kw):
    r = client.request(method, path, headers=H_, **kw)
    assert r.status_code == 200, f"{method} {path}: {r.text}"
    return r.json()


def wait(client, job_id, timeout=300):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in call(client, "GET", "/api/jobs?all=true")["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.3)
    raise TimeoutError


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_app(Settings(token="t", data_dir=tmp_path, models_dir=ROOT / "models"), registry=CapabilityRegistry())
    ) as c:
        yield c


def captions_for(media_id, truth):
    """Subtítulos con una palabra cada 0,4 s dentro de cada intervención (tiempos de origen conocidos)."""
    segments, n = [], 0
    for k, (a, b, _v) in enumerate(truth):
        words = []
        t = a + 0.05
        while t + 0.3 < b:
            n += 1
            words.append({"id": f"w{n}", "text": f"palabra{n}", "start": int(t * F), "end": int((t + 0.3) * F)})
            t += 0.4
        segments.append({"id": f"s{k}", "words": words})
    return {"id": "cs", "media_id": media_id, "language": "es", "segments": segments}


@needs_model
def test_the_api_separates_speakers_labels_the_captions_as_one_undoable_step(client, conversation):
    assert call(client, "GET", "/api/diarization/info")["installed"]
    call(client, "POST", "/api/projects", json={"name": "Hablantes"})
    media = call(client, "POST", "/api/project/media/import", json={"paths": [str(conversation["mp4"])]})["imported"][
        0
    ]["id"]
    job = call(client, "POST", "/api/diarization", json={"media_id": media})
    done = wait(client, job["id"])
    assert done["status"] == "done", done
    did = done["result"]["diarization_id"]
    assert done["result"]["speakers"] == 3 and done["result"]["turns"] == len(conversation["truth"])
    summary = call(client, "GET", f"/api/diarization/{did}")
    assert "turns" not in summary and [s["label"] for s in summary["speakers"]] == [
        "Hablante 1",
        "Hablante 2",
        "Hablante 3",
    ]
    assert call(client, "GET", f"/api/diarization/{did}?full=true")["turns"][0]["speaker"] == 0

    r = client.post(f"/api/diarization/{did}/apply", headers=H_)
    assert r.status_code == 400 and r.json()["code"] == "diarization.no_captions"  # primero hacen falta subtítulos

    call(
        client,
        "POST",
        "/api/project/edit",
        json={"op": "captions.set", "set": captions_for(media, conversation["truth"])},
    )
    full = call(client, "GET", f"/api/diarization/{did}?full=true")
    sabina_label = next(s["label"] for s in full["speakers"] if s["id"] == full["turns"][0]["speaker"])
    new_name = call(
        client,
        "POST",
        f"/api/diarization/{did}/rename",
        json={"speaker": full["turns"][0]["speaker"], "label": "Sabina"},
    )
    assert "Sabina" in [s["label"] for s in new_name["speakers"]] and sabina_label != "Sabina"
    r = client.post(f"/api/diarization/{did}/rename", json={"speaker": 1, "label": "sabina"}, headers=H_)
    assert r.status_code == 400 and r.json()["code"] == "diarization.duplicate_label"
    r = client.post(f"/api/diarization/{did}/rename", json={"speaker": 9, "label": "X"}, headers=H_)
    assert r.json()["code"] == "diarization.unknown_speaker"

    before = call(client, "GET", "/api/project/history")["history"]
    applied = call(client, "POST", f"/api/diarization/{did}/apply")
    assert applied["tagged"] > 10 and applied["without_speaker"] <= 2
    assert len(call(client, "GET", "/api/project/history")["history"]) == len(before) + 1

    doc = call(client, "GET", "/api/project")["document"]
    voice_of = {k: v for k, (_a, _b, v) in enumerate(conversation["truth"])}
    by_voice: dict[str, set] = {}
    for k, seg in enumerate(doc["captions"][0]["segments"]):
        for w in seg["words"]:
            by_voice.setdefault(voice_of[k], set()).add(w.get("speaker"))
    assert by_voice[SABINA] == {"Sabina"}  # todas las palabras de Sabina llevan su nombre
    assert len(by_voice[DAVID]) == 1 and len(by_voice[ZIRA]) == 1 and by_voice[DAVID] != by_voice[ZIRA]
    assert None not in by_voice[SABINA] | by_voice[DAVID] | by_voice[ZIRA]

    r = client.post(f"/api/diarization/{did}/apply", headers=H_)
    assert r.json()["code"] == "diarization.no_change"  # ya estaba etiquetado
    call(client, "POST", "/api/project/undo")
    doc = call(client, "GET", "/api/project")["document"]
    assert all("speaker" not in w for s in doc["captions"][0]["segments"] for w in s["words"])
    call(client, "POST", "/api/project/redo")
    call(client, "POST", "/api/diarization/clear", json={"media_id": media})
    doc = call(client, "GET", "/api/project")["document"]
    assert all("speaker" not in w for s in doc["captions"][0]["segments"] for w in s["words"])
    assert call(client, "DELETE", f"/api/diarization/{did}")["analyses"] == []


def test_the_api_refuses_without_the_model_or_with_bad_input(tmp_path, conversation):
    with TestClient(
        create_app(Settings(token="t", data_dir=tmp_path, models_dir=tmp_path / "vacio"), registry=CapabilityRegistry())
    ) as c:
        assert call(c, "GET", "/api/diarization/info")["installed"] is False
        call(c, "POST", "/api/projects", json={"name": "Sin modelo"})
        media = call(c, "POST", "/api/project/media/import", json={"paths": [str(conversation["mp4"])]})["imported"][0][
            "id"
        ]
        r = c.post("/api/diarization", json={"media_id": media}, headers=H_)
        assert r.status_code in (400, 409) and r.json()["code"] == "models.not_installed"
        assert c.get("/api/diarization/nada", headers=H_).json()["code"] == "diarization.unknown"


@needs_model
def test_the_api_validates_the_request(client, conversation):
    call(client, "POST", "/api/projects", json={"name": "Validar"})
    media = call(client, "POST", "/api/project/media/import", json={"paths": [str(conversation["mp4"])]})["imported"][
        0
    ]["id"]
    for body, code in (
        ({"media_id": "nada"}, "media.unknown"),
        ({"media_id": media, "num_speakers": 0}, "diarization.bad_speakers"),
        ({"media_id": media, "threshold": 2}, "diarization.bad_threshold"),
    ):
        r = client.post("/api/diarization", json=body, headers=H_)
        assert r.status_code in (400, 404) and r.json()["code"] == code, (body, r.text)
