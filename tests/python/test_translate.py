"""Fase 13 sin modelos nuevos: traducción de subtítulos con el modelo de lenguaje local (Qwen3-8B, ya instalado).

La cuenta del tiempo y el filtro de respuestas, sin modelo (un proveedor de prueba que contesta lo que se le indica);
después, de punta a punta con el modelo REAL: traducir al inglés, exportar el SRT traducido sin tocar el proyecto, usar la
traducción en el montaje como un paso deshacible."""

import itertools
import json
import re
import time

import pytest
from test_phase10b_proofread import SEC, H, client, llm_installed  # noqa: F401  (fixture del proyecto con sync.mp4)

from vedit_ai.llm.translate import translate
from vedit_engine.captions.translation import plausible, translated_set


class Echo:
    """Proveedor de prueba: devuelve para cada texto la respuesta indicada (o nada)."""

    def __init__(self, answers: dict[str, str]):
        self.answers = answers

    def chat_json(self, system, user, schema, **_kw):
        items = [json.loads(line) for line in re.findall(r"^\{.*\}$", user, flags=re.M)]
        return {"items": [{"id": it["id"], "text": self.answers[it["text"]]} for it in items if it["text"] in self.answers]}


def _set(texts: list[str]) -> dict:
    n = itertools.count()
    segments, t = [], 0
    for text in texts:
        words = []
        for w in text.split():
            words.append({"id": f"w{next(n)}", "text": w, "start": t, "end": t + SEC // 4})
            t += SEC // 4
        segments.append({"id": f"s{len(segments)}", "words": words})
        t += SEC // 2
    return {"id": "set1", "media_id": "m", "language": "es", "segments": segments}


def test_the_translation_takes_exactly_the_time_of_each_original_subtitle():
    cset = _set(["hola a todos", "hoy vamos a cocinar una tortilla"])
    ids = (f"n{i}" for i in itertools.count())
    new, missing = translated_set(cset, {"s0": "hello everyone", "s1": "today we are going to cook an omelette"}, "en",
                                  lambda: next(ids))  # fmt: skip
    assert missing == 0 and new["language"] == "en" and new["source"]["translated_from"] == "es"
    for old, seg in zip(cset["segments"], new["segments"], strict=True):
        assert seg["words"][0]["start"] == old["words"][0]["start"] and seg["words"][-1]["end"] == old["words"][-1]["end"]
        assert all(a["end"] <= b["start"] for a, b in zip(seg["words"], seg["words"][1:], strict=False))
    assert " ".join(w["text"] for w in new["segments"][1]["words"]) == "today we are going to cook an omelette"
    assert cset["segments"][0]["words"][0]["text"] == "hola"  # el original no se toca


def test_empty_or_absurd_answers_are_left_in_the_original_language():
    assert plausible("hola a todos", "hello everyone")
    assert not plausible("hola a todos", "") and not plausible("sí", "x" * 40)
    cset = _set(["hola a todos", "adiós"])
    new, missing = translated_set(cset, {"s0": "hello everyone", "s1": "goodbye " * 30}, "en", lambda: "x")
    assert missing == 1 and [w["text"] for w in new["segments"][1]["words"]] == ["adiós"]
    res = translate(Echo({"hola a todos": "hello everyone", "adiós": ""}), [
        {"segment_id": "s0", "text": "hola a todos"}, {"segment_id": "s1", "text": "adiós"}], "en")  # fmt: skip
    assert res["translations"] == {"s0": "hello everyone"} and res["discarded"] == 1 and res["reviewed"] == 2
    with pytest.raises(ValueError):
        translate(Echo({}), [], "klingon")


def test_translation_needs_subtitles_and_a_known_language(client):  # noqa: F811
    r = client.post("/api/captions/translate", json={"target": "xx"}, headers=H)
    assert r.json()["code"] == "translate.bad_language"
    langs = client.get("/api/captions/translate/languages", headers=H).json()["languages"]
    assert {"id": "en", "name": "inglés"} in langs
    r = client.post("/api/captions/translate/no-existe/use", headers=H)
    assert r.json()["code"] == "translate.unknown"


TEXTS = ["hola a todos y bienvenidos al canal", "hoy vamos a cocinar una tortilla de patatas",
         "primero pelamos las patatas", "después las freímos con aceite de oliva"]  # fmt: skip


@pytest.mark.integration
@pytest.mark.skipif(not llm_installed(), reason="El modelo de lenguaje y llama.cpp no están instalados")
def test_with_the_real_model_subtitles_are_translated_exported_and_used(client):  # noqa: F811
    if not client.get("/api/ai/status", headers=H).json()["llm"]["ready"]:
        pytest.skip("El modelo de lenguaje no está listo")
    cset = _set(TEXTS)
    cset["media_id"] = client.media_id
    client.post("/api/project/edit", json={"op": "captions.set", "set": cset}, headers=H)
    job = client.post("/api/captions/translate", json={"target": "en"}, headers=H).json()
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        done = next(j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["id"] == job["id"])
        if done["status"] in ("done", "failed", "cancelled"):
            break
        time.sleep(1)
    assert done["status"] == "done", done
    result = done["result"]
    texts = result["sets"]["set1"]["translations"]
    print(f"\n{result['translated']}/{result['reviewed']} traducidos; {result['llm']}")
    for k, v in texts.items():
        print(f"  {k}: {v}")
    assert result["translated"] == len(TEXTS)
    english = " ".join(texts.values()).lower()
    for word in ("hello", "welcome", "today", "potato", "olive"):  # palabras que una traducción correcta debe tener
        assert word in english, (word, english)
    assert not any(w in english for w in ("hola", "patatas", "aceite"))

    before = client.get("/api/project", headers=H).json()["document"]["captions"]
    exported = client.post(f"/api/captions/translate/{job['id']}/export", json={"format": "srt"}, headers=H).json()
    srt = open(exported["path"], encoding="utf-8").read()  # noqa: SIM115
    assert "(en)" in exported["path"] and "hello" in srt.lower() and "00:00:00,000 --> " in srt
    assert client.get("/api/project", headers=H).json()["document"]["captions"] == before  # exportar no toca el proyecto

    used = client.post(f"/api/captions/translate/{job['id']}/use", headers=H)
    assert used.status_code == 200, used.text
    now = client.get("/api/project", headers=H).json()["document"]["captions"][0]
    assert now["language"] == "en" and now["segments"][0]["words"][0]["start"] == 0
    assert now["segments"][-1]["words"][-1]["end"] == before[0]["segments"][-1]["words"][-1]["end"]  # mismos tiempos
    assert client.get("/api/project/history", headers=H).json()["history"][0]["label"] == "Traducir subtítulos al inglés"
    client.post("/api/project/undo", headers=H)
    assert client.get("/api/project", headers=H).json()["document"]["captions"] == before  # un paso lo devuelve
