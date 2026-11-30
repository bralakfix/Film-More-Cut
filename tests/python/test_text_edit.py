"""Edición por transcripción (Fase 10, punto 7): borrar palabras del texto corta el montaje.

Primero la cuenta de los tramos con subtítulos sintéticos; después, de punta a punta con voz real: Whisper transcribe, se
borra una frase desde la API, el montaje se acorta en todas las pistas, se deshace y se rehace, se exporta y se vuelve a
transcribir el AUDIO EXPORTADO para comprobar que la frase ya no se oye y el resto sí."""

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
from vedit_core.errors import VeditError
from vedit_engine.captions.textedit import MAX_PAUSE, cut_label, word_cut_ranges
from vedit_engine.media import ffmpeg

H = {TOKEN_HEADER: "t"}
ROOT = Path(__file__).resolve().parents[2]


def _cue(cid: str, words: list[tuple[str, float, float]]) -> dict:
    return {"id": cid, "words": [{"id": f"{cid}-{i}", "text": t, "start": round(a * SEC), "end": round(b * SEC)}
                                 for i, (t, a, b) in enumerate(words)]}  # fmt: skip


CUES = [
    _cue("c1", [("Hola", 0.0, 0.4), ("a", 0.5, 0.6), ("todos", 0.7, 1.1)]),
    _cue("c2", [("esto", 1.3, 1.6), ("sobra", 1.7, 2.1)]),
    _cue("c3", [("y", 4.0, 4.1), ("esto", 4.2, 4.5), ("queda", 4.6, 5.0)]),
]


def test_contiguous_words_give_one_range_up_to_the_next_word():
    assert word_cut_ranges(CUES, [("c1", "c1-1"), ("c1", "c1-2")]) == [(round(0.5 * SEC), round(1.3 * SEC))]
    # Seguidas aunque estén en subtítulos distintos: un solo tramo.
    assert word_cut_ranges(CUES, [("c1", "c1-2"), ("c2", "c2-0")]) == [(round(0.7 * SEC), round(1.7 * SEC))]


def test_a_long_pause_after_the_cut_is_not_taken_whole():
    (start, end), = word_cut_ranges(CUES, [("c2", "c2-0"), ("c2", "c2-1")])  # fmt: skip
    assert start == round(1.3 * SEC) and end == round(2.1 * SEC) + MAX_PAUSE  # la pausa de 1,9 s queda en 0,5 s
    assert word_cut_ranges(CUES, [("c3", "c3-2")]) == [(round(4.6 * SEC), round(5.0 * SEC))]  # última palabra


def test_separate_picks_give_separate_ranges_and_bad_picks_are_refused():
    assert len(word_cut_ranges(CUES, [("c1", "c1-0"), ("c3", "c3-1")])) == 2
    with pytest.raises(VeditError) as exc:
        word_cut_ranges(CUES, [])
    assert exc.value.code == "transcript.nothing_selected"
    with pytest.raises(VeditError) as exc:
        word_cut_ranges(CUES, [("c1", "no-existe")])
    assert exc.value.code == "transcript.unknown_word"
    assert cut_label(CUES, [("c2", "c2-0"), ("c2", "c2-1")]) == "Cortar texto: «esto sobra»"


# ---- De punta a punta con voz real ----------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    models = ROOT / "models"
    if not (models / "whisper" / "whisper-large-v3-turbo" / "install.json").is_file():
        pytest.skip("El modelo Whisper large-v3-turbo no está instalado")
    data = tmp_path_factory.mktemp("texto")
    app = create_app(Settings(token="t", data_dir=data, models_dir=models), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def _wait(client, job_id, timeout=300):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in client.get("/api/jobs?all=true", headers=H).json()["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.3)
    raise TimeoutError(job_id)


def _total(client) -> int:
    tracks = client.get("/api/project", headers=H).json()["document"]["timeline"]["tracks"]
    return max(c["timeline_start"] + c["duration"] for t in tracks for c in t["clips"])


@pytest.mark.integration
def test_deleting_a_sentence_from_the_text_removes_it_from_the_export(client, speech_files, tmp_path):
    client.post("/api/projects", json={"name": "Texto"}, headers=H)
    (m,) = client.post("/api/project/media/import", json={"paths": [str(speech_files["mp4"])]}, headers=H).json()["imported"]
    job = client.post("/api/project/captions/transcribe", json={"media_id": m["id"], "profile": "es-MX"}, headers=H).json()
    assert _wait(client, job["id"])["status"] == "done"
    client.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0}, headers=H)
    cues = client.get("/api/project/captions", headers=H).json()["cues"]
    assert len(cues) >= 3
    victim = cues[1]
    victim_words = tts.normalize(victim["text"])
    before, total_before = [c["text"] for c in cues], _total(client)

    r = client.post("/api/project/transcript/cut", json={"words": [{"cue_id": victim["id"], "word_id": w["id"]}
                                                                  for w in victim["words"]]}, headers=H)  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["label"].startswith("Cortar texto: «")
    after = client.get("/api/project/captions", headers=H).json()["cues"]
    shown = " ".join(c["text"] for c in after)
    assert victim["text"] not in shown and len(after) == len(cues) - 1
    removed = total_before - _total(client)
    expected = cues[2]["words"][0]["start"] - victim["words"][0]["start"]  # hasta la palabra siguiente (≤ 0,5 s de pausa)
    assert abs(removed - min(expected, victim["words"][-1]["end"] - victim["words"][0]["start"] + MAX_PAUSE)) <= SEC // 15
    assert after[1]["start"] < cues[2]["start"]  # lo de después se adelantó

    client.post("/api/project/undo", headers=H)  # un solo paso deshace el corte
    assert [c["text"] for c in client.get("/api/project/captions", headers=H).json()["cues"]] == before
    client.post("/api/project/redo", headers=H)
    assert len(client.get("/api/project/captions", headers=H).json()["cues"]) == len(cues) - 1

    exp = client.post("/api/project/export", json={"profile_id": "review-540p"}, headers=H).json()
    done = _wait(client, exp["id"])
    assert done["status"] == "done" and done["result"]["ok"], done.get("error")
    heard = asr_engine.transcribe(
        model_dir=ROOT / "models" / "whisper" / "whisper-large-v3-turbo", ffmpeg=ffmpeg.find_ffmpeg().ffmpeg,
        media_path=Path(done["result"]["path"]), temp_dir=tmp_path, profile="es-MX",
    )  # fmt: skip
    heard_words = tts.normalize(" ".join(w["text"] for s in heard["segments"] for w in s["words"]))
    text = " ".join(heard_words)
    assert " ".join(victim_words) not in text, "la frase borrada ya no se oye"
    kept = tts.normalize(" ".join(c["text"] for c in after))
    hits = sum(1 for w in kept if w in heard_words) / len(kept)
    assert hits >= 0.9, hits  # el resto se sigue oyendo
