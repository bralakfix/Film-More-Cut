"""Fase 10b · corrección de subtítulos con el modelo de lenguaje local: filtro de propuestas, aplicar como una operación
y medida real con erratas inyectadas (si el modelo está instalado)."""

import itertools
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vedit_ai.llm.proofread import acceptable, proofread, word_changes
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry

SEC = 705_600_000
TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}
ROOT = Path(__file__).resolve().parents[2]

# Frases con UNA errata típica del reconocimiento de voz o de ortografía, y su forma correcta.
PAIRS = [
    ("hoy vamos a ver como se hace", "hoy vamos a ver cómo se hace"),
    ("la cancion me gusto mucho", "la canción me gustó mucho"),
    ("tenemos que hecharle ganas", "tenemos que echarle ganas"),
    ("haber si mañana sale el sol", "a ver si mañana sale el sol"),
    ("no se si venga mi hermano", "no sé si venga mi hermano"),
    ("esto es una prueva sencilla", "esto es una prueba sencilla"),
    ("el examen estubo muy facil", "el examen estuvo muy fácil"),
    ("compramos tres kilos de arros", "compramos tres kilos de arroz"),
    ("la reunion empieza a las cinco", "la reunión empieza a las cinco"),
    ("vamos a la playa en vacasiones", "vamos a la playa en vacaciones"),
    ("mi papa trabaja en un hospital", "mi papá trabaja en un hospital"),
    ("ya llego el paquete que pedi", "ya llegó el paquete que pedí"),
    ("el camion se quedo sin gasolina", "el camión se quedó sin gasolina"),
    ("tengo que ir al vanco temprano", "tengo que ir al banco temprano"),
    ("la pelicula duro dos horas", "la película duró dos horas"),
    ("quiero aprender ingles este año", "quiero aprender inglés este año"),
    ("el niño se callo de la bicicleta", "el niño se cayó de la bicicleta"),
    ("me voy a dormir porque estoy cansado", "me voy a dormir porque estoy cansado"),  # correcta: no tocar
    ("despues de comer salimos a caminar", "después de comer salimos a caminar"),
    ("el clima esta muy agradable hoy", "el clima está muy agradable hoy"),
    ("necesito un lapiz y una hoja", "necesito un lápiz y una hoja"),
    ("la musica estaba muy fuerte", "la música estaba muy fuerte"),
    ("ayer fuimos al centro comercial", "ayer fuimos al centro comercial"),  # correcta: no tocar
    ("el telefono no tiene bateria", "el teléfono no tiene batería"),
    ("la comida estuvo deliciosa", "la comida estuvo deliciosa"),  # correcta: no tocar
    ("hay que llevar el perro al beterinario", "hay que llevar el perro al veterinario"),
    ("mi abuela cosina muy rico", "mi abuela cocina muy rico"),
    ("el autobus paso muy temprano", "el autobús pasó muy temprano"),
    ("vamos a estudiar matematicas", "vamos a estudiar matemáticas"),
    ("este video es para principiantes", "este video es para principiantes"),  # correcta: no tocar
]


class FakeProvider:
    """Devuelve lo que se le diga para cada texto (para probar el filtro sin el modelo)."""

    model_id = "falso"

    def __init__(self, answers: dict[str, str]):
        self.answers = answers

    def chat_json(self, system, user, schema, **_kw):
        import json
        import re

        items = [json.loads(line) for line in re.findall(r"^\{.*\}$", user, flags=re.M)]
        return {"items": [{"id": it["id"], "text": self.answers.get(it["text"], it["text"])} for it in items]}


def test_only_small_corrections_are_accepted():
    assert acceptable("esto es una prueva", "esto es una prueba")
    assert acceptable("no se si venga", "No sé si venga")
    assert not acceptable("esto es una prueva", "esto es una prueva")  # sin cambios
    assert not acceptable("bueno pues este o sea la verdad", "la verdad")  # quita la forma de hablar
    assert not acceptable("me gusta el café por la mañana", "prefiero tomar té cuando amanece")  # reescribe
    assert word_changes("ya llego el paquete", "ya llegó el paquete") == [{"from": "llego", "to": "llegó"}]


def test_proofread_keeps_fixes_and_drops_rewrites():
    segs = [{"set_id": "a", "segment_id": f"g{i}", "text": t} for i, t in enumerate(
        ["esto es una prueva", "bueno pues este o sea la verdad", "todo bien", "la cancion me gusto"])]  # fmt: skip
    fake = FakeProvider({
        "esto es una prueva": "esto es una prueba", "bueno pues este o sea la verdad": "la verdad",
        "la cancion me gusto": "la canción me gustó",
    })  # fmt: skip
    res = proofread(fake, segs)
    assert [(s["segment_id"], s["text"]) for s in res["suggestions"]] == [("g0", "esto es una prueba"),
                                                                          ("g3", "la canción me gustó")]  # fmt: skip
    assert res["rejected"] == 1 and res["reviewed"] == 4


@pytest.fixture
def client(tmp_path, media_files):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        c.post("/api/projects", json={"name": "Subtítulos"}, headers=H)
        (m,) = c.post("/api/project/media/import", json={"paths": [str(media_files["sync.mp4"])]}, headers=H).json()["imported"]
        c.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0, "duration": 8 * SEC}, headers=H)
        c.media_id = m["id"]
        yield c


def _set_captions(client, texts: list[str]) -> dict:
    n = itertools.count()
    segments, t = [], 0
    for text in texts:
        words = []
        for w in text.split():
            words.append({"id": f"w{next(n)}", "text": w, "start": t, "end": t + SEC // 5})
            t += SEC // 5
        segments.append({"id": f"s{len(segments)}", "words": words})
        t += SEC // 10
    cset = {"id": "set1", "media_id": client.media_id, "language": "es", "segments": segments}
    r = client.post("/api/project/edit", json={"op": "captions.set", "set": cset}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["document"]["captions"][0]


def test_accepted_corrections_are_one_undoable_step_that_keeps_word_times(client):
    cset = _set_captions(client, ["hola a todos", "esto es una prueva"])
    before = cset["segments"][1]["words"]
    items = [
        {"set_id": "set1", "segment_id": "s1", "original": "esto es una prueva", "text": "esto es una prueba"},
        {"set_id": "set1", "segment_id": "s0", "original": "hola a todas", "text": "Hola a todos"},  # ya cambió: se omite
    ]
    r = client.post("/api/captions/proofread/apply", json={"items": items}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["applied"] == 1 and r.json()["skipped"] == 1
    after = client.get("/api/project", headers=H).json()["document"]["captions"][0]["segments"][1]["words"]
    assert [w["text"] for w in after] == ["esto", "es", "una", "prueba"]
    assert [(w["start"], w["end"]) for w in after] == [(w["start"], w["end"]) for w in before]  # mismos tiempos
    assert client.get("/api/project/history", headers=H).json()["history"][0]["label"] == "Corregir subtítulo"
    client.post("/api/project/undo", headers=H)
    words = client.get("/api/project", headers=H).json()["document"]["captions"][0]["segments"][1]["words"]
    assert words[-1]["text"] == "prueva"


def llm_installed():
    return (ROOT / "models" / "llm" / "qwen3-8b-q4km" / "install.json").is_file() and (ROOT / "models" / "runtime").exists()


@pytest.mark.integration
@pytest.mark.skipif(not llm_installed(), reason="El modelo de lenguaje y llama.cpp no están instalados")
def test_with_the_real_model_typos_are_fixed_without_harming_correct_text(client):
    if not client.get("/api/ai/status", headers=H).json()["llm"]["ready"]:
        pytest.skip("El modelo de lenguaje no está listo")
    _set_captions(client, [wrong for wrong, _ in PAIRS])
    job = client.post("/api/captions/proofread", headers=H).json()
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        done = next(j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["id"] == job["id"])
        if done["status"] in ("done", "failed", "cancelled"):
            break
        time.sleep(1)
    assert done["status"] == "done", done
    result = done["result"]
    by_seg = {s["segment_id"]: s["text"] for s in result["suggestions"]}
    norm = lambda s: " ".join(s.lower().split()).strip(".,¡!¿?")  # noqa: E731  (mayúsculas y punto final no cuentan)
    fixed = sum(1 for i, (w, r) in enumerate(PAIRS) if w != r and norm(by_seg.get(f"s{i}", w)) == norm(r))
    typos = sum(1 for w, r in PAIRS if w != r)
    broken = sum(1 for i, (w, r) in enumerate(PAIRS) if f"s{i}" in by_seg and norm(by_seg[f"s{i}"]) != norm(r))
    print(f"\ncorregidas {fixed}/{typos}; propuestas incorrectas {broken}/{len(by_seg)}; "
          f"rechazadas por el filtro {result['rejected']}; {result['llm']}")  # fmt: skip
    for i, (w, r) in enumerate(PAIRS):
        got = by_seg.get(f"s{i}", w)
        if norm(got) != norm(r):
            print(f"  {'SIN TOCAR' if f's{i}' not in by_seg else 'DISTINTA '}  {w!r} -> {got!r}  (esperada {r!r})")
    # Daño: palabras que estaban bien y la propuesta cambia (una corrección a medias no es daño).
    harmed = 0
    for i, (w, r) in enumerate(PAIRS):
        if f"s{i}" in by_seg:
            ok_before = [a == b for a, b in zip(w.split(), r.split(), strict=False)]
            harmed += sum(1 for k, (good, got) in enumerate(zip(ok_before, by_seg[f"s{i}"].split(), strict=False))
                          if good and norm(got) != norm(w.split()[k]))  # fmt: skip
    untouched = sum(1 for i, (w, r) in enumerate(PAIRS) if w == r and f"s{i}" not in by_seg)
    print(f"  palabras correctas cambiadas: {harmed}; frases correctas sin tocar: {untouched}/{len(PAIRS) - typos}")
    assert fixed >= 0.55 * typos  # cobertura (medido el 2026-10-26: 17 de 26, 65 %)
    assert harmed == 0 and untouched == len(PAIRS) - typos  # no empeora nada ni toca lo que está bien
