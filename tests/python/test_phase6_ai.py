"""Fase 6: la IA propone gráficos a partir de la transcripción; el usuario acepta o rechaza y queda marcado como `ai_suggested`."""

import itertools
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from p6_helpers import solid_video
from timeline_helpers import SEC

from vedit_ai.graphics import find_candidates, refine, select, sentences_from_words
from vedit_ai.graphics.suggest import MIN_GAP_S
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.graphics import validate_scene
from vedit_engine.plugins import PluginCatalog

H = {TOKEN_HEADER: "t"}
ROOT = Path(__file__).resolve().parents[2]


def words(spec):
    """[(inicio_s, texto)] → palabras de 0,3 s (cada 0,35 s) con tiempos en flicks de origen."""
    n, out = itertools.count(1), []
    for start, text in spec:
        t = start
        for tok in text.split():
            out.append({"text": tok, "start": int(t * SEC), "end": int((t + 0.3) * SEC), "id": f"w{next(n)}"})
            t += 0.35
    return out


SPEC = [
    (1, "Hola, me llamo Ana García."),
    (6, "El 40 por ciento de las personas compra en línea."),
    (11, "Primero, define tu objetivo. Segundo, elige una plataforma. Tercero, mide los resultados."),
    (24, "Antes lo hacíamos a mano y después lo automatizamos."),
    (30, "Lo más importante: medir todo."),
    (35, "Un dashboard se llama panel de control y resume las cifras clave."),
]


def candidates():
    return find_candidates(sentences_from_words(words(SPEC)))


# ---- Detectores ------------------------------------------------------------------------------------------------------------


def test_sentences_are_split_at_the_end_punctuation():
    ss = sentences_from_words(words(SPEC))
    assert len(ss) == 8 and ss[0].text == "Hola, me llamo Ana García."
    assert ss[1].start == 6 * SEC and ss[1].end > ss[1].start


def by_kind():
    out = {}
    for c in candidates():
        out.setdefault(c.kind, []).append(c)
    return out


def test_every_kind_of_concept_is_found_with_evidence_from_the_text():
    found = by_kind()
    assert set(found) == {"intro", "number", "steps", "compare", "highlight", "definition"}
    number = found["number"][0]
    assert number.template == "builtin.graphics.counter"
    assert number.params["number"] == 40 and number.params["suffix"] == "%" and "personas" in number.params["label"]
    intro = found["intro"][0]
    assert intro.params["name"] == "Ana García" and intro.template == "builtin.graphics.lower-third"
    steps = found["steps"][0].params
    assert [steps[f"step{i}"] for i in (1, 2, 3)] == [
        "define tu objetivo",
        "elige una plataforma",
        "mide los resultados",
    ]
    compare = found["compare"][0].params
    assert (
        compare["left_title"] == "Antes"
        and "a mano" in compare["left_text"]
        and "automatizamos" in compare["right_text"]
    )
    assert "medir todo" in found["highlight"][0].params["text"]
    d = found["definition"][0].params
    assert "dashboard" in d["title"].lower() and d["body"].startswith("panel de control")


@pytest.mark.parametrize(
    ("text", "number", "suffix", "decimals"),
    [
        ("Creció un 12,5% en un año.", 12.5, "%", 1),
        ("Son 3 millones de usuarios.", 3, " M", 0),
        ("Lo repetí 4 veces seguidas.", 4, " veces", 0),
    ],
)
def test_number_formats(text, number, suffix, decimals):
    (c,) = [c for c in find_candidates(sentences_from_words(words([(0, text)]))) if c.kind == "number"]
    assert (c.params["number"], c.params["suffix"], c.params["decimals"]) == (number, suffix, decimals)


@pytest.mark.parametrize(
    "text", ["Hoy hace buen tiempo.", "Soy muy feliz hoy.", "Eso fue antes.", "Fue una gran idea."]
)
def test_ordinary_sentences_do_not_trigger_anything(text):
    assert find_candidates(sentences_from_words(words([(0, text)]))) == []


def test_selection_keeps_the_best_and_separates_proposals():
    cands = candidates()
    chosen = select(cands, lambda s: s.start / SEC)
    starts = [c.sentence.start / SEC for c in chosen]
    assert starts == sorted(starts)
    assert all(b - a >= MIN_GAP_S for a, b in zip(starts, starts[1:], strict=False))
    assert select(cands, lambda s: None) == []  # nada de lo que no está en el montaje
    two_close = [c for c in cands if c.kind in ("steps", "compare")][:1] + [c for c in cands if c.kind == "intro"]
    kept = select(two_close, lambda s: 10.0)  # todo en el mismo instante: solo queda el de mayor confianza
    assert len(kept) == 1


def test_every_proposal_makes_a_valid_scene_from_its_template():
    cat = PluginCatalog.load()
    for c in candidates():
        rec = cat.get(c.template, "graphics_template")
        import json

        from vedit_engine.graphics import instantiate

        scene = instantiate(
            json.loads(rec.read_file(rec.entry["scene"])),
            rec.config_schema,
            c.params,
            aspect=16 / 9,
            duration=4 * SEC,
            plugin_id=c.template,
        )
        validate_scene(scene)


# ---- Modelo de lenguaje (falso) --------------------------------------------------------------------------------------------


class FakeLLM:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def chat_json(self, system, user, schema, **_kw):
        self.calls.append((user, schema))
        return self.reply


def test_the_model_only_rewrites_labels_and_never_the_numbers():
    (c,) = [c for c in by_kind()["number"]]
    llm = FakeLLM({"keep": True, "reason": "Cifra clave", "label": "Compra en línea " + "x" * 200, "number": 99})
    res = refine(c, llm)
    assert res["params"]["number"] == 40 and res["params"]["suffix"] == "%"  # la cifra viene del texto, no del modelo
    assert res["params"]["label"].startswith("Compra en línea") and len(res["params"]["label"]) <= 60
    assert "number" not in llm.calls[0][1]["properties"] and "label" in llm.calls[0][1]["properties"]
    assert res["keep"] is True and res["reason"] == "Cifra clave"


def test_the_model_can_discard_a_proposal():
    c = by_kind()["highlight"][0]
    res = refine(c, FakeLLM({"keep": False, "reason": "No aporta", "text": ""}))
    assert (
        res["keep"] is False and res["params"]["text"] == c.params["text"]
    )  # sin texto nuevo, se conserva el original


# ---- API: proponer, aceptar, rechazar ----------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token="t", data_dir=tmp_path), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def wait_jobs(client, types, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        jobs = [j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["type"] in types]
        if jobs and all(j["status"] in ("done", "failed", "cancelled") for j in jobs):
            return jobs
        time.sleep(0.2)
    raise TimeoutError


def edit(client, **body):
    r = client.post("/api/project/edit", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def project(client, tmp_path):
    video = solid_video(tmp_path / "long.mp4", "gray", dur=45, w=320, h=180)
    client.post("/api/projects", json={"name": "Fase 6"}, headers=H)
    r = client.post("/api/project/media/import", headers=H, json={"paths": [str(video)]})
    mid = r.json()["imported"][0]["id"]
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:  # espera a que terminen los trabajos de miniaturas y forma de onda
        jobs = client.get("/api/jobs", headers=H).json()["jobs"]
        if jobs and all(j["status"] in ("done", "failed") for j in jobs):
            break
        time.sleep(0.2)
    edit(client, op="clip.add", media_id=mid, start=0)
    n, segs = itertools.count(1), []
    for spec in SPEC:
        ws = [{"id": f"x{next(n)}", "text": w["text"], "start": w["start"], "end": w["end"]} for w in words([spec])]
        segs.append({"id": f"s{next(n)}", "words": ws})
    cset = {
        "id": "set1",
        "media_id": mid,
        "language": "es",
        "created_at": "2026-10-22T00:00:00+00:00",
        "source": {},
        "segments": segs,
    }
    edit(client, op="captions.set", set=cset)
    return mid


def test_suggesting_requires_a_transcript(client):
    client.post("/api/projects", json={"name": "Sin voz"}, headers=H)
    r = client.post("/api/ai/graphics/suggest", json={"use_llm": False}, headers=H)
    assert r.status_code == 400 and "transcribe" in r.json()["user_message"].lower()


def test_proposals_can_be_accepted_or_rejected_and_are_marked_as_ai(client, project):
    job = client.post("/api/ai/graphics/suggest", json={"use_llm": False}, headers=H).json()
    (done,) = [j for j in wait_jobs(client, {"ai.graphics"}) if j["id"] == job["id"]]
    assert done["status"] == "done", done
    data = client.get("/api/ai/graphics", headers=H).json()
    items = data["items"]
    assert {i["kind"] for i in items} >= {"number", "steps", "compare"} and all(
        i["status"] == "proposed" for i in items
    )
    assert all(i["start"] >= 0 and i["duration"] > 0 for i in items)

    before = client.get("/api/project", headers=H).json()
    assert not any(
        t["kind"] == "graphics" for t in before["document"]["timeline"]["tracks"]
    )  # la IA no toca nada sin aceptar
    number = next(i for i in items if i["kind"] == "number")
    r = client.post(f"/api/ai/graphics/{number['id']}/accept", json={}, headers=H)
    assert r.status_code == 200, r.text
    doc = r.json()["edit"]["document"]
    clips = [c for t in doc["timeline"]["tracks"] if t["kind"] == "graphics" for c in t["clips"]]
    assert (
        len(clips) == 1
        and clips[0]["origin"] == "ai_suggested"
        and clips[0]["template"]["id"] == "builtin.graphics.counter"
    )
    assert clips[0]["template"]["params"]["number"] == 40 and clips[0]["timeline_start"] == number["start"]

    again = client.post(f"/api/ai/graphics/{number['id']}/accept", json={}, headers=H)
    assert again.status_code == 400  # no se acepta dos veces

    other = next(i for i in items if i["kind"] == "steps")
    client.post(f"/api/ai/graphics/{other['id']}/reject", headers=H)
    statuses = {i["id"]: i["status"] for i in client.get("/api/ai/graphics", headers=H).json()["items"]}
    assert statuses[number["id"]] == "accepted" and statuses[other["id"]] == "rejected"

    undone = client.post("/api/project/undo", headers=H).json()  # aceptar fue UNA operación deshacible
    assert not any(t["kind"] == "graphics" for t in undone["document"]["timeline"]["tracks"])


def llm_installed():
    return (ROOT / "models" / "llm" / "qwen3-8b-q4km" / "install.json").is_file() and (
        ROOT / "models" / "runtime"
    ).exists()


@pytest.mark.skipif(not llm_installed(), reason="El modelo de lenguaje y llama.cpp no están instalados")
def test_with_the_real_local_language_model(client, project):
    status = client.get("/api/ai/status", headers=H).json()
    if not status["llm"]["ready"]:
        pytest.skip("El modelo de lenguaje no está listo")
    job = client.post("/api/ai/graphics/suggest", json={"use_llm": True}, headers=H).json()
    (done,) = [j for j in wait_jobs(client, {"ai.graphics"}, timeout=400) if j["id"] == job["id"]]
    assert done["status"] == "done", done
    data = client.get("/api/ai/graphics", headers=H).json()
    assert data["items"], "el modelo descartó todas las propuestas"
    assert any("Etiquetas redactadas" in n for n in data["notes"]), data["notes"]
    number = [i for i in data["items"] if i["kind"] == "number"]
    if number:
        assert number[0]["params"]["number"] == 40  # la cifra no la cambia el modelo
    for item in data["items"]:
        assert item["llm"] and item["llm"]["keep"] is True
