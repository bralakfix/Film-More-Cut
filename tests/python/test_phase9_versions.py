"""Fase 9 · versiones alternativas: operaciones, generación (limpia y corta) y recorrido por la API con exportación."""

import time

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC, edit, make_doc

from vedit_ai import versions
from vedit_ai.versions.scoring import heuristic_score
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_core.jsonpatch import apply_patch
from vedit_engine.captions.project import project_cues
from vedit_engine.timeline import apply_edit, timeline_end

H = {TOKEN_HEADER: "t"}
LOW = ["Bueno pues este eso.", "O sea ya sabes.", "Ok vale."]
RICH = [
    "Hoy vamos a configurar la base de datos del sistema.",
    "El servidor necesita 8 gigas de memoria para funcionar.",
    "Primero instala el paquete y después reinicia el servicio.",
    "Con esto terminamos la configuración inicial.",
]
SENTENCES = [
    (0.5, RICH[0]),
    (4.2, LOW[0]),
    (6.2, RICH[1]),
    (10.0, LOW[1]),
    (12.0, RICH[2]),
    (16.0, LOW[2]),
    (17.4, RICH[3]),
]


def caption_set(media_id):
    segments = []
    n = 0
    for start, text in SENTENCES:
        words, t = [], start
        for tok in text.split():
            n += 1
            words.append(
                {"id": f"w{n}", "text": tok, "start": int(t * SEC), "end": int((t + 0.28) * SEC), "probability": 0.95}
            )
            t += 0.31
        segments.append({"id": f"s{n}", "words": words})
    return {
        "id": "set1",
        "media_id": media_id,
        "language": "es",
        "created_at": "2026-10-22T00:00:00+00:00",
        "source": {},
        "segments": segments,
    }


@pytest.fixture
def doc20(media_files):
    d, ids = make_doc(media_files, ["long_720p.mp4"])
    d, info = edit(d, op="clip.add", media_id=ids["long_720p.mp4"], start=0, duration=20 * SEC)
    d, _ = edit(d, op="captions.set", set=caption_set(ids["long_720p.mp4"]))
    return d


def words_of(doc):
    return [w["text"] for c in project_cues(doc) for w in c["words"]]


# ---- Puntuación ---------------------------------------------------------------------------------------------------------------


def test_the_heuristic_puts_filler_sentences_below_content_sentences():
    low = [heuristic_score(s.rstrip(".").split()) for s in LOW]
    rich = [heuristic_score(s.rstrip(".").split()) for s in RICH]
    assert max(low) < min(rich), (low, rich)
    assert heuristic_score([]) == 0.0


# ---- Operaciones ---------------------------------------------------------------------------------------------------------------


def test_save_restore_rename_delete_are_undoable_and_keep_the_version(doc20):
    d, info = edit(doc20, op="version.save", name="Original")
    vid = info["version_id"]
    assert (
        d["versions"][0]["name"] == "Original"
        and d["versions"][0]["duration"] == 20 * SEC
        and d["versions"][0]["kind"] == "manual"
    )
    cut, _ = edit(d, op="timeline.remove_ranges", ranges=[{"start": 2 * SEC, "end": 6 * SEC}], ripple=True)
    assert timeline_end(cut) == 16 * SEC
    back, _ = edit(cut, op="version.restore", version_id=vid)
    assert timeline_end(back) == 20 * SEC and back["versions"] == cut["versions"]  # la versión sigue guardada
    result = apply_edit(cut, {"op": "version.restore", "version_id": vid})
    new, inverse = apply_patch(cut, result.patch)
    undone, _ = apply_patch(new, inverse)
    assert undone == cut  # un solo parche reversible
    renamed, _ = edit(d, op="version.rename", version_id=vid, name="  La buena ")
    assert renamed["versions"][0]["name"] == "La buena"
    gone, _ = edit(renamed, op="version.delete", version_id=vid)
    assert gone["versions"] == []


@pytest.mark.parametrize(
    ("edit_args", "code"),
    [
        ({"op": "version.restore", "version_id": "nada"}, "timeline.unknown_version"),
        ({"op": "version.delete", "version_id": "nada"}, "timeline.unknown_version"),
        ({"op": "version.rename", "version_id": "nada", "name": "x"}, "timeline.unknown_version"),
        ({"op": "version.save", "name": "x" * 81}, "timeline.bad_argument"),
        ({"op": "version.save", "name": "   "}, "timeline.bad_argument"),
        ({"op": "version.add", "version": {"kind": "raro", "tracks": []}}, "timeline.bad_argument"),
        ({"op": "version.add", "version": {"name": "x"}}, "timeline.bad_argument"),
    ],
)
def test_bad_version_requests_are_refused(doc20, edit_args, code):
    with pytest.raises(VeditError) as exc:
        apply_edit(doc20, edit_args)
    assert exc.value.code == code


def test_an_empty_timeline_cannot_be_saved_and_there_is_a_limit(media_files, doc20):
    empty, _ = make_doc(media_files, ["long_720p.mp4"])
    with pytest.raises(VeditError) as exc:
        apply_edit(empty, {"op": "version.save"})
    assert exc.value.code == "timeline.empty_timeline"
    d = doc20
    for _ in range(20):
        d, _ = edit(d, op="version.save")
    with pytest.raises(VeditError) as exc:
        apply_edit(d, {"op": "version.save"})
    assert exc.value.code == "timeline.too_many_versions"


def test_a_generated_version_is_checked_like_any_montage(doc20):
    bad = [
        {
            "id": "t1",
            "kind": "video",
            "clips": [{"id": "c1", "media_id": "no-existe", "source_in": 0, "timeline_start": 0, "duration": SEC}],
        }
    ]
    with pytest.raises(VeditError):
        apply_edit(doc20, {"op": "version.add", "version": {"name": "rota", "kind": "short", "tracks": bad}})


# ---- Generación -----------------------------------------------------------------------------------------------------------------


def silences_between_sentences():
    """Los silencios que confirma el audio: los huecos entre frases (de 0,2 s después de la última palabra al inicio de la siguiente)."""
    out, prev_end = [], None
    for start, text in SENTENCES:
        if prev_end is not None and start - prev_end > 0.6:
            out.append((int((prev_end + 0.1) * SEC), int((start - 0.1) * SEC)))
        prev_end = start + 0.31 * len(text.split())
    return out


def test_a_clean_version_removes_dead_air_but_keeps_every_sentence(doc20):
    media_id = doc20["media"][0]["id"]
    without = versions.generate(doc20, "clean")
    assert without.removed == 0  # sin silencios confirmados por el audio, las pausas no se tocan
    result = versions.generate(doc20, "clean", silences={media_id: silences_between_sentences()})
    assert result.kind == "clean" and result.duration < result.original and not result.dropped and result.reached
    new = {**doc20, "timeline": {**doc20["timeline"], "tracks": result.tracks}}
    assert len(words_of(new)) >= 0.9 * len(words_of(doc20))
    assert all(
        any(w in words_of(new) for w in s.rstrip(".").split()[:2]) for s in LOW + RICH
    )  # ninguna frase desaparece


def test_a_short_version_drops_filler_sentences_first_keeps_the_first_and_last_and_hits_the_target(doc20):
    result = versions.generate(doc20, "short", 10.0)
    assert result.reached and result.duration <= 10.2 * SEC and result.method == "heuristic"
    dropped = [d.text for d in result.dropped]
    assert all(t in dropped for t in LOW)  # el relleno se va primero
    assert RICH[0] not in dropped and RICH[-1] not in dropped  # la primera y la última frase se conservan
    scores = [d.score for d in sorted(result.dropped, key=lambda d: d.score)]
    assert scores == sorted(scores)
    new = {**doc20, "timeline": {**doc20["timeline"], "tracks": result.tracks}}
    assert "Hoy" in words_of(new) and "inicial." in words_of(new)
    meta = result.meta()
    assert meta["target_s"] == 10.0 and meta["removed_s"] == pytest.approx(
        (result.original - result.duration) / SEC, abs=0.01
    )


def test_an_unreachable_target_gives_the_shortest_version_and_says_so(doc20):
    result = versions.generate(doc20, "short", 5.0)
    assert not result.reached and any("lo más corta posible" in n for n in result.notes)
    assert result.duration < 20 * SEC and RICH[0] and RICH[-1] not in [d.text for d in result.dropped]


def test_a_longer_target_than_the_montage_only_cleans(doc20):
    result = versions.generate(doc20, "short", 60.0)
    assert result.reached and not result.dropped


@pytest.mark.parametrize(("kind", "target"), [("larga", None), ("short", None), ("short", 2.0)])
def test_bad_generation_requests_are_refused(doc20, kind, target):
    with pytest.raises(VeditError):
        versions.generate(doc20, kind, target)


def test_without_subtitles_there_is_nothing_to_base_a_version_on(media_files):
    d, ids = make_doc(media_files, ["long_720p.mp4"])
    d, _ = edit(d, op="clip.add", media_id=ids["long_720p.mp4"], start=0, duration=5 * SEC)
    with pytest.raises(VeditError) as exc:
        versions.generate(d, "clean")
    assert exc.value.code == "versions.no_transcript"


def test_generation_keeps_other_tracks_in_sync_by_cutting_them_too(media_files, doc20):
    d, vt = edit(doc20, op="track.add", kind="video")
    d, _ = edit(
        d, op="clip.add", media_id=doc20["media"][0]["id"], start=0, duration=20 * SEC, track_id=vt["track_id"]
    )  # otra pista de video
    result = versions.generate(d, "short", 10.0)
    ends = [max(c["timeline_start"] + c["duration"] for c in t["clips"]) for t in result.tracks if t["clips"]]
    assert max(ends) - min(ends) <= SEC // 15 and max(ends) <= 10.3 * SEC


# ---- Por la API ----------------------------------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(token="t", data_dir=tmp_path), registry=CapabilityRegistry())) as c:
        yield c


def call(client, method, path, **kw):
    r = client.request(method, path, headers=H, **kw)
    assert r.status_code == 200, f"{method} {path}: {r.text}"
    return r.json()


def wait(client, job_id, timeout=240):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in call(client, "GET", "/api/jobs")["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.2)
    raise TimeoutError


@pytest.fixture
def project(client, media_files):
    call(client, "POST", "/api/projects", json={"name": "Versiones"})
    imp = call(client, "POST", "/api/project/media/import", json={"paths": [str(media_files["long_720p.mp4"])]})
    mid = imp["imported"][0]["id"]
    call(
        client, "POST", "/api/project/edit", json={"op": "clip.add", "media_id": mid, "start": 0, "duration": 20 * SEC}
    )
    call(client, "POST", "/api/project/edit", json={"op": "captions.set", "set": caption_set(mid)})
    return mid


def total(client):
    doc = call(client, "GET", "/api/project")["document"]
    return timeline_end(doc), doc


def test_generate_restore_export_and_delete_through_the_api(client, project):
    assert call(client, "GET", "/api/versions")["has_captions"] is True
    saved = call(client, "POST", "/api/versions", json={"name": "Completa"})["versions"]
    assert saved[0]["name"] == "Completa" and saved[0]["delta"] == 0
    job = call(client, "POST", "/api/versions/generate", json={"kind": "short", "target_s": 10, "use_llm": False})
    done = wait(client, job["id"])
    assert done["status"] == "done", done
    assert (
        done["result"]["reached"] and done["result"]["duration_s"] <= 10.2 and done["result"]["method"] == "heuristic"
    )
    listing = call(client, "GET", "/api/versions")["versions"]
    short = next(v for v in listing if v["kind"] == "short")
    assert short["name"] == "Corta (10 s)" and short["delta"] < 0 and short["meta"]["dropped"]
    assert total(client)[0] == 20 * SEC  # generar NO cambia el montaje actual

    exp = call(client, "POST", f"/api/versions/{short['id']}/export", json={"profile_id": "review-540p"})
    assert wait(client, exp["id"])["status"] == "done"
    out = wait(client, exp["id"])["result"]
    assert abs(out["duration_s"] - short["duration"] / SEC) <= 0.07 and total(client)[0] == 20 * SEC

    call(client, "POST", f"/api/versions/{short['id']}/restore")
    assert abs(total(client)[0] - short["duration"]) <= SEC // 30
    call(client, "POST", "/api/project/undo")
    assert total(client)[0] == 20 * SEC  # restaurar fue UN paso
    names = [v["name"] for v in call(client, "DELETE", f"/api/versions/{short['id']}")["versions"]]
    assert names == ["Completa"]


def test_the_api_refuses_bad_generation_requests_and_unknown_versions(client, project):
    for body, code in (
        ({"kind": "larga"}, "versions.bad_kind"),
        ({"kind": "short"}, "versions.bad_target"),
        ({"kind": "short", "target_s": 1}, "versions.bad_target"),
    ):
        r = client.post("/api/versions/generate", json=body, headers=H)
        assert r.status_code == 400 and r.json()["code"] == code, (body, r.text)
    assert client.post("/api/versions/nada/restore", headers=H).status_code == 400
    assert client.post("/api/versions/nada/export", json={}, headers=H).json()["code"] == "timeline.unknown_version"


def test_without_transcription_the_api_says_what_to_do_first(client, media_files):
    call(client, "POST", "/api/projects", json={"name": "Sin subtítulos"})
    imp = call(client, "POST", "/api/project/media/import", json={"paths": [str(media_files["long_720p.mp4"])]})
    call(
        client,
        "POST",
        "/api/project/edit",
        json={"op": "clip.add", "media_id": imp["imported"][0]["id"], "start": 0, "duration": 5 * SEC},
    )
    r = client.post("/api/versions/generate", json={"kind": "clean"}, headers=H)
    assert r.status_code == 400 and r.json()["code"] == "versions.no_transcript"
    assert call(client, "GET", "/api/versions")["has_captions"] is False


def llm_installed():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    return (root / "models" / "llm" / "qwen3-8b-q4km" / "install.json").is_file() and (
        root / "models" / "runtime"
    ).exists()


@pytest.mark.skipif(not llm_installed(), reason="El modelo de lenguaje y llama.cpp no están instalados")
def test_with_the_real_local_model_the_sentences_are_rated_and_the_short_version_still_hits_the_target(client, project):
    if not call(client, "GET", "/api/versions")["llm"]["ready"]:
        pytest.skip("El modelo de lenguaje no está listo")
    job = call(client, "POST", "/api/versions/generate", json={"kind": "short", "target_s": 10, "use_llm": True})
    done = wait(client, job["id"], timeout=600)
    assert done["status"] == "done", done
    assert done["result"]["method"] == "llm" and done["result"]["duration_s"] <= 10.2 * 1.5
    short = next(v for v in call(client, "GET", "/api/versions")["versions"] if v["kind"] == "short")
    kept_first_and_last = RICH[0] not in [d["text"] for d in short["meta"]["dropped"]] and RICH[-1] not in [
        d["text"] for d in short["meta"]["dropped"]
    ]
    assert kept_first_and_last
    print("frases quitadas por el modelo:", [(d["text"], d["score"]) for d in short["meta"]["dropped"]])
