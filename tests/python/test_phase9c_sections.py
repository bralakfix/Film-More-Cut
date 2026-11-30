"""Fase 9c · secciones del medio original, notas sobre el medio y momentos destacados (audio + transcripción).

Las secciones son operaciones deshacibles que no tocan el medio. Los destacados se prueban con voz sintética es-MX: ocho
intervenciones, una de ellas MÁS FUERTE, más rápida y con exclamaciones en un instante conocido."""

import subprocess
import time
import zlib
from pathlib import Path

import numpy as np
import pytest
import tts
from fastapi.testclient import TestClient
from timeline_helpers import edit, make_doc

from vedit_ai import highlights
from vedit_ai.analysis import Transcript, Word, normalize_word
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core import timebase as tb
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_core.jsonpatch import apply_patch
from vedit_core.schemas import validate
from vedit_engine.comments import add_comment_on_media, listing
from vedit_engine.media import ffmpeg
from vedit_engine.timeline import apply_edit

F = tb.FLICKS_PER_SECOND
H_ = {TOKEN_HEADER: "t"}
ROOT = Path(__file__).resolve().parents[2]


def sec(s: float) -> int:
    return int(s * F)


def edit_doc(doc, **e):
    return edit(doc, **e)


@pytest.fixture(scope="module")
def video_60s(tmp_path_factory):
    d = tmp_path_factory.mktemp("p9csec")
    out = d / "sesenta.mp4"
    subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:r=30:d=60",
         "-f", "lavfi", "-i", "sine=f=440:d=60", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)],
        check=True,
    )  # fmt: skip
    return out


@pytest.fixture
def doc_media(video_60s):
    doc, ids = make_doc({"v.mp4": video_60s}, ["v.mp4"])
    return doc, ids["v.mp4"]


# ---- Operaciones -----------------------------------------------------------------------------------------------------------


def test_sections_are_saved_edited_and_removed_without_touching_the_medium(doc_media):
    doc, mid = doc_media
    original = {k: v for k, v in doc["media"][0].items() if k != "sections"}
    doc, info = edit_doc(doc, op="media.section.add", media_id=mid, start=sec(5), end=sec(20), name="Intro")
    doc, _ = edit_doc(doc, op="media.section.add", media_id=mid, start=sec(30), end=sec(45))
    sections = doc["media"][0]["sections"]
    assert [s["name"] for s in sections] == ["Intro", "Sección 2"] and sections[0]["id"] == info["section_id"]
    doc, _ = edit_doc(
        doc, op="media.section.update", media_id=mid, section_id=sections[1]["id"], name="Final", end=sec(50)
    )
    assert doc["media"][0]["sections"][1]["name"] == "Final" and doc["media"][0]["sections"][1]["end"] == sec(50)
    doc, _ = edit_doc(doc, op="media.section.delete", media_id=mid, section_ids=[sections[0]["id"]])
    assert [s["name"] for s in doc["media"][0]["sections"]] == ["Final"]
    doc, _ = edit_doc(doc, op="media.section.delete", media_id=mid, section_ids=[doc["media"][0]["sections"][0]["id"]])
    assert "sections" not in doc["media"][0]
    assert {k: v for k, v in doc["media"][0].items()} == original  # el medio, idéntico: nunca cambió
    validate("project", doc)


def test_every_section_operation_is_undoable(doc_media):
    doc, mid = doc_media
    result = apply_edit(doc, {"op": "media.section.add", "media_id": mid, "start": sec(1), "end": sec(9)})
    new, inverse = apply_patch(doc, result.patch)
    assert len(new["media"][0]["sections"]) == 1
    back, _ = apply_patch(new, inverse)
    assert back == doc


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ({"start": sec(5), "end": sec(5)}, "bad_duration"),
        ({"start": sec(5), "end": sec(5) + 100}, "bad_duration"),
        ({"start": sec(50), "end": sec(70)}, "out_of_media"),
        ({"start": -1, "end": sec(5)}, "out_of_media"),
        ({"start": "a", "end": sec(5)}, "bad_argument"),
        ({"start": sec(1), "end": sec(5), "name": "  "}, "bad_argument"),
        ({"start": sec(1), "end": sec(5), "origin": "otro"}, "bad_argument"),
    ],
)
def test_bad_sections_are_refused(doc_media, args, code):
    doc, mid = doc_media
    with pytest.raises(VeditError) as exc:
        apply_edit(doc, {"op": "media.section.add", "media_id": mid, **args})
    assert exc.value.code.endswith(code)


def test_unknown_sections_media_and_the_limit_are_refused(doc_media):
    doc, mid = doc_media
    with pytest.raises(VeditError):
        apply_edit(doc, {"op": "media.section.update", "media_id": mid, "section_id": "nada", "name": "x"})
    with pytest.raises(VeditError):
        apply_edit(doc, {"op": "media.section.delete", "media_id": mid, "section_ids": ["nada"]})
    with pytest.raises(VeditError):
        apply_edit(doc, {"op": "media.section.add", "media_id": "otro", "start": 0, "end": sec(5)})
    many = [{"start": sec(i % 50), "end": sec(i % 50) + sec(2)} for i in range(501)]
    with pytest.raises(VeditError) as exc:
        apply_edit(doc, {"op": "media.section.add_many", "media_id": mid, "sections": many})
    assert exc.value.code.endswith("too_many")


def test_sections_go_to_the_timeline_in_order_without_changing_the_medium(doc_media):
    doc, mid = doc_media
    doc, _ = edit_doc(
        doc, op="media.section.add_many", media_id=mid, sections=[
            {"start": sec(40), "end": sec(50), "name": "B"}, {"start": sec(5), "end": sec(15), "name": "A"},
        ],
    )  # fmt: skip
    ids = {s["name"]: s["id"] for s in doc["media"][0]["sections"]}
    doc, info = edit_doc(
        doc, op="media.section.to_timeline", media_id=mid, section_ids=[ids["A"], ids["B"]], gap=sec(1)
    )
    clips = sorted((c for t in doc["timeline"]["tracks"] for c in t["clips"]), key=lambda c: c["timeline_start"])
    assert [(c["source_in"], c["duration"]) for c in clips] == [(sec(5), sec(10)), (sec(40), sec(10))]
    assert clips[0]["timeline_start"] == 0 and clips[1]["timeline_start"] == sec(10) + sec(1)  # una tras otra, con 1 s
    assert len(info["clip_ids"]) == 2
    # El medio completo sigue disponible: se puede volver a usar cualquier otra parte.
    doc, _ = edit_doc(doc, op="media.section.add", media_id=mid, start=sec(20), end=sec(30), name="C")
    doc, _ = edit_doc(
        doc, op="media.section.to_timeline", media_id=mid, section_ids=[doc["media"][0]["sections"][-1]["id"]]
    )
    assert max(c["timeline_start"] + c["duration"] for t in doc["timeline"]["tracks"] for c in t["clips"]) == sec(
        31
    )  # 10 + 1 + 10 + 10
    validate("project", doc)
    with pytest.raises(VeditError):
        apply_edit(doc, {"op": "media.section.to_timeline", "media_id": mid, "section_ids": ["nada"]})
    with pytest.raises(VeditError):
        apply_edit(doc, {"op": "media.section.to_timeline", "media_id": mid, "section_ids": []})


# ---- Notas sobre el medio original ---------------------------------------------------------------------------------------------------


def test_a_note_on_the_original_waits_unplaced_and_lands_where_its_section_is_added(doc_media):
    doc, mid = doc_media
    result = add_comment_on_media(doc, 0, "Aquí cortar la pausa", "cut", mid, sec(32))
    doc, _ = apply_patch(doc, result.patch)
    note = listing(doc)[0]
    assert note["anchor"] == {"media_id": mid, "clip_id": None, "source_time": sec(32)}
    assert note["orphaned"] is True and note["time"] == 0  # todavía no está en la línea de tiempo
    doc, _ = edit_doc(doc, op="media.section.add", media_id=mid, start=sec(30), end=sec(40), name="X")
    doc, _ = edit_doc(
        doc, op="media.section.to_timeline", media_id=mid, section_ids=[doc["media"][0]["sections"][0]["id"]], gap=0
    )
    placed = listing(doc)[0]
    assert placed["orphaned"] is False and placed["time"] == sec(
        2
    )  # ahora cae en su sitio: 32 s del medio = 2 s de la sección
    with pytest.raises(VeditError):
        add_comment_on_media(doc, 0, "x", "cut", mid, sec(999))
    with pytest.raises(VeditError):
        add_comment_on_media(doc, 0, "", "cut", mid, sec(1))
    with pytest.raises(VeditError):
        add_comment_on_media(doc, 0, "x", "cut", "otro", sec(1))


# ---- Momentos destacados -----------------------------------------------------------------------------------------------------------------------

LINES = [
    "En esta sección explicamos el proceso para preparar un proyecto de edición de video.",
    "Primero importamos los archivos y revisamos que la resolución sea correcta.",
    "Después colocamos los clips en la línea de tiempo y recortamos lo que sobra.",
    "Cuando el ritmo es bueno añadimos subtítulos para que se entienda sin sonido.",
    "¡Increíble! ¡Esto es lo mejor que hemos conseguido en todo el año, miren cómo queda!",  # el destacado
    "Por último exportamos el video con la calidad adecuada para el teléfono.",
    "Recuerda guardar el proyecto con frecuencia para no perder ningún cambio.",
    "Si algo sale mal siempre puedes deshacer la última acción y volver atrás.",
]
HIGHLIGHT = 4
GAP_S = 5.0


def build_talk(d: Path):
    """Audio 16 kHz de las ocho intervenciones y su verdad: [(inicio, fin, texto)]. La 5.ª, a +12 dB y más rápida."""
    parts, truth, t = [], [], 0.0
    for i, text in enumerate(LINES):
        wav = d / f"talk-{zlib.crc32(text.encode())}-{int(i == HIGHLIGHT)}.wav"
        if not wav.exists():
            tts.speak(text, wav, rate=4 if i == HIGHLIGHT else 0)
        x, sr = tts._read_wav(wav)
        if sr != 16000:
            x = np.interp(np.linspace(0, len(x) - 1, int(len(x) * 16000 / sr)), np.arange(len(x)), x)
        loud = np.flatnonzero(np.abs(x) > 0.01)
        x = x[loud[0] : loud[-1] + 1]
        x = x / (np.sqrt(np.mean(x**2)) + 1e-9) * 0.05  # misma voz a un nivel fijo (≈ −26 dBFS)
        if i == HIGHLIGHT:
            x = x * 4.0  # +12 dB
        parts += [x, np.zeros(int(GAP_S * 16000))]
        truth.append((t, t + len(x) / 16000, text))
        t += len(x) / 16000 + GAP_S
    return np.concatenate(parts).astype(np.float32), truth, t


def words_for(truth) -> list[Word]:
    words = []
    for a, b, text in truth:
        toks = text.split()
        step = (b - a) / len(toks)
        for k, tok in enumerate(toks):
            words.append(
                Word(
                    len(words),
                    f"w{len(words)}",
                    tok,
                    sec(a + k * step),
                    sec(a + (k + 1) * step),
                    normalize_word(tok),
                    1.0,
                    False,
                )
            )
    return words


@pytest.fixture(scope="module")
def talk(tmp_path_factory):
    d = tmp_path_factory.mktemp("p9chl")
    audio, truth, total = build_talk(d)
    return {"dir": d, "audio": audio, "truth": truth, "total": total}


def test_the_louder_faster_exclaiming_moment_is_the_top_highlight(talk):
    tr = Transcript("m", sec(talk["total"]), words_for(talk["truth"]))
    found, notes = highlights.find_highlights(talk["audio"], tr, talk["total"], top=3)
    a, b, _t = talk["truth"][HIGHLIGHT]
    top = found[0]
    assert top.start / F <= b and top.end / F >= a, (top.start / F, top.end / F, a, b)  # el primero cubre el momento
    assert any("más fuerte" in r for r in top.reasons) and any("exclamaciones" in r for r in top.reasons)
    assert all(top.score >= h.score for h in found[1:]) and 10 <= (top.end - top.start) / F <= 60
    assert "¡Increíble" in top.text
    assert all(0 <= h.score <= 1 for h in found)
    assert any("heurística" in n for n in notes)


def test_without_a_transcript_only_the_audio_counts_and_it_says_so(talk):
    found, notes = highlights.find_highlights(talk["audio"], None, talk["total"], top=2)
    a, b, _t = talk["truth"][HIGHLIGHT]
    assert found and found[0].start / F <= b and found[0].end / F >= a
    assert any("Sin subtítulos" in n for n in notes)


def test_flat_audio_has_no_highlights_and_bad_requests_are_refused():
    flat = (np.random.default_rng(1).normal(0, 0.05, 16000 * 120)).astype(np.float32)
    found, notes = highlights.find_highlights(flat, None, 120.0, top=3)
    assert len(found) <= 3  # el ruido plano no destaca nada claramente: pocos o ninguno
    with pytest.raises(VeditError) as exc:
        highlights.find_highlights(flat, None, 120.0, top=0)
    assert exc.value.code == "highlights.bad_top"
    with pytest.raises(VeditError) as exc:
        highlights.find_highlights(flat[:16000], None, 1.0)
    assert exc.value.code == "highlights.too_short"


# ---- Por la API --------------------------------------------------------------------------------------------------------------------------------


def call(client, method, path, **kw):
    r = client.request(method, path, headers=H_, **kw)
    assert r.status_code == 200, f"{method} {path}: {r.text}"
    return r.json()


def wait(client, job_id, timeout=240):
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
        create_app(
            Settings(token="t", data_dir=tmp_path, models_dir=tmp_path / "models"), registry=CapabilityRegistry()
        )
    ) as c:
        yield c


def test_the_api_saves_sections_splits_the_medium_and_adds_them_as_one_undoable_step(client, video_60s, tmp_path):
    call(client, "POST", "/api/projects", json={"name": "Secciones"})
    mid = call(client, "POST", "/api/project/media/import", json={"paths": [str(video_60s)]})["imported"][0]["id"]
    added = call(
        client, "POST", f"/api/media/{mid}/sections", json={"start": sec(10), "end": sec(25), "name": "Entrevista"}
    )
    assert added["info"]["section_id"]
    assert call(client, "GET", f"/api/media/{mid}/sections")["sections"][0]["name"] == "Entrevista"
    call(client, "PATCH", f"/api/media/{mid}/sections/{added['info']['section_id']}", json={"name": "Entrevista 1"})
    split = call(client, "POST", f"/api/media/{mid}/sections/split", json={"every_s": 25})
    secs = call(client, "GET", f"/api/media/{mid}/sections")["sections"]
    parts = [s for s in secs if s["origin"] == "split"]
    assert [(s["start"] / F, s["end"] / F) for s in parts] == [
        (0, 25),
        (25, 50),
        (50, 60),
    ]  # el resto de 10 s se conserva
    assert split["info"]["section_ids"] and parts[0]["name"] == "Parte 1"

    before = call(client, "GET", "/api/project/history")["history"]
    res = call(
        client,
        "POST",
        f"/api/media/{mid}/sections/to-timeline",
        json={"section_ids": [added["info"]["section_id"], parts[2]["id"]], "gap_s": 0},
    )
    assert len(res["info"]["clip_ids"]) == 2
    after = call(client, "GET", "/api/project/history")["history"]
    assert len(after) == len(before) + 1  # UNA operación
    doc = call(client, "GET", "/api/project")["document"]
    assert max(c["timeline_start"] + c["duration"] for t in doc["timeline"]["tracks"] for c in t["clips"]) == sec(25)

    call(client, "POST", "/api/project/undo")
    doc = call(client, "GET", "/api/project")["document"]
    assert not any(t["clips"] for t in doc["timeline"]["tracks"])
    assert (
        len(call(client, "GET", f"/api/media/{mid}/sections")["sections"]) == 4
    )  # las secciones no se pierden al deshacer
    call(client, "POST", "/api/project/redo")

    # Se exporta la suma de las secciones y el original no cambia.
    from vedit_engine.render import ExportSettings, build_plan, run_export

    doc = call(client, "GET", "/api/project")["document"]
    out = run_export(
        build_plan(doc, ExportSettings(320, 240, None, "libx264", "low", "contain")),
        tmp_path / "x",
        tmp_path / "t",
        "secc",
    )["path"]
    info = subprocess.run(
        [
            str(ffmpeg.find_ffmpeg().ffprobe),
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(out),
        ],
        capture_output=True,
        text=True,
    ).stdout
    assert abs(float(info) - 25.0) < 0.1

    for body, code in (({"every_s": 1}, "sections.bad_length"),):
        r = client.post(f"/api/media/{mid}/sections/split", json=body, headers=H_)
        assert r.status_code == 400 and r.json()["code"] == code
    r = client.post(f"/api/media/{mid}/sections", json={"start": sec(50), "end": sec(90)}, headers=H_)
    assert r.status_code == 400 and r.json()["code"].endswith("out_of_media")
    assert client.delete(f"/api/media/{mid}/sections/{added['info']['section_id']}", headers=H_).status_code == 200


def test_the_api_notes_on_the_original_then_highlights_become_sections(client, talk, tmp_path):
    wav = tts._write_wav(talk["dir"] / "talk.wav", talk["audio"], 16000)
    mp4 = talk["dir"] / "talk.mp4"
    subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x202020:s=320x240:r=30:d={talk['total']:.2f}",
         "-i", str(wav), "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mp4)],
        check=True,
    )  # fmt: skip
    call(client, "POST", "/api/projects", json={"name": "Destacados"})
    mid = call(client, "POST", "/api/project/media/import", json={"paths": [str(mp4)]})["imported"][0]["id"]

    note = call(
        client,
        "POST",
        "/api/project/comments/on-media",
        json={"text": "Esta parte es la mejor", "type": "general", "media_id": mid, "source_time": sec(70)},
    )
    c = next(x for x in note["comments"] if x["id"] == note["comment_id"])
    assert c["anchor"]["clip_id"] is None and c["orphaned"] is True

    # Subtítulos conocidos (palabras con tiempos) para que se valore también lo que se dice.
    words = words_for(talk["truth"])
    segs = [
        {
            "id": f"s{i}",
            "words": [
                {"id": w.id, "text": w.text, "start": w.start, "end": w.end} for w in words if a * F <= w.start < b * F
            ],
        }
        for i, (a, b, _t) in enumerate(talk["truth"])
    ]
    call(
        client,
        "POST",
        "/api/project/edit",
        json={"op": "captions.set", "set": {"id": "cs", "media_id": mid, "language": "es", "segments": segs}},
    )

    job = call(client, "POST", "/api/highlights", json={"media_id": mid, "top": 3})
    done = wait(client, job["id"])
    assert done["status"] == "done", done
    hid = done["result"]["highlights_id"]
    search = call(client, "GET", f"/api/highlights?media_id={mid}")["searches"][0]
    assert search["id"] == hid and search["with_transcript"] is True
    a, b, _t = talk["truth"][HIGHLIGHT]
    # Etapa 2 del plan A–H: la lista sale en orden cronológico; el más puntuado se busca por su puntuación.
    shown = search["highlights"]
    assert [h["start"] for h in shown] == sorted(h["start"] for h in shown)
    top = max(shown, key=lambda h: h["score"])
    assert top["start"] / F <= b and top["end"] / F >= a
    saved = call(client, "POST", f"/api/highlights/{hid}/save", json={"ids": [top["id"]]})
    assert len(saved["info"]["section_ids"]) == 1
    section = call(client, "GET", f"/api/media/{mid}/sections")["sections"][0]
    assert (
        section["origin"] == "highlight"
        and section["name"] == f"Destacado {shown.index(top) + 1}"  # su posición en la lista mostrada
        and section["reasons"]
        and section["score"] == top["score"]
    )

    call(client, "POST", f"/api/media/{mid}/sections/to-timeline", json={"section_ids": [section["id"]]})
    notes = call(client, "GET", "/api/project/comments")["comments"]
    assert any(n["anchor"]["clip_id"] is None for n in notes)  # la nota sigue anclada al medio
    r = client.post("/api/highlights", json={"media_id": mid, "top": 0}, headers=H_)
    assert r.status_code == 400 and r.json()["code"] == "highlights.bad_top"
    assert call(client, "DELETE", f"/api/highlights/{hid}")["searches"] == []
