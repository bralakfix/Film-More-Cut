"""Fase 7 por la API: perfiles de edición, memoria de estilo y el flujo completo de feedback (comentario → propuesta →
confirmación → lote → reversión)."""

import itertools
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.media import ffmpeg

pytestmark = pytest.mark.integration
H = {TOKEN_HEADER: "t"}
SPEC = [(0.5, "Hola mundo esto es una prueba"), (4.0, "Segundo texto aquí"), (6.0, "Tercera frase final")]


def make_app(data_dir):
    return create_app(Settings(token="t", data_dir=data_dir), registry=CapabilityRegistry())


@pytest.fixture
def client(tmp_path):
    with TestClient(make_app(tmp_path)) as c:
        yield c


@pytest.fixture(scope="module")
def music(tmp_path_factory):
    path = tmp_path_factory.mktemp("p7api") / "music.wav"
    cmd = [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i"]
    subprocess.run([*cmd, "sine=frequency=220:sample_rate=48000:duration=8", "-ac", "2", str(path)], check=True)
    return path


def edit(client, **body):
    r = client.post("/api/project/edit", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def caption_set(media_id):
    n = itertools.count(1)
    segments = []
    for start, text in SPEC:
        words, t = [], start
        for tok in text.split():
            words.append(
                {
                    "id": f"w{next(n)}",
                    "text": tok,
                    "start": int(t * SEC),
                    "end": int((t + 0.3) * SEC),
                    "probability": 0.95,
                }
            )
            t += 0.35
        segments.append({"id": f"s{next(n)}", "words": words})
    return {
        "id": "set1",
        "media_id": media_id,
        "language": "es",
        "created_at": "2026-10-22T00:00:00+00:00",
        "source": {},
        "segments": segments,
    }


@pytest.fixture
def project(client, media_files, music):
    """Video de 8 s con subtítulos y música debajo."""
    client.post("/api/projects", json={"name": "Fase 7"}, headers=H)
    imp = client.post(
        "/api/project/media/import", headers=H, json={"paths": [str(media_files["sync.mp4"]), str(music)]}
    ).json()
    v, m = (x["id"] for x in imp["imported"])
    edit(client, op="clip.add", media_id=v, start=0, duration=8 * SEC)
    track = edit(client, op="track.add", kind="music")["info"]["track_id"]
    edit(client, op="clip.add", media_id=m, start=0, duration=8 * SEC, track_id=track)
    edit(client, op="captions.set", set=caption_set(v))
    return v, m


def doc(client):
    return client.get("/api/project", headers=H).json()["document"]


def add_comment(client, text, t, type_="general"):
    r = client.post("/api/project/comments", json={"text": text, "type": type_, "time": int(t * SEC)}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["comment_id"]


def comment(client, cid):
    return next(c for c in client.get("/api/project/comments", headers=H).json()["comments"] if c["id"] == cid)


def interpret(client, ids=None):
    r = client.post("/api/feedback/interpret", json={"comment_ids": ids, "use_llm": False}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["proposals"]


# ---- Perfiles ------------------------------------------------------------------------------------------------------------------


def test_there_are_ten_builtin_profiles_and_none_is_broken(client):
    data = client.get("/api/profiles", headers=H).json()
    builtin = [p for p in data["profiles"] if p["builtin"]]
    assert len(builtin) == 10 and all(not p["problems"] for p in builtin), [
        (p["id"], p["problems"]) for p in builtin if p["problems"]
    ]


def test_applying_a_profile_stores_a_snapshot_in_the_project_and_undo_removes_it(client, project):
    r = client.post("/api/project/profile", json={"profile_id": "entrevista"}, headers=H)
    assert r.status_code == 200, r.text
    snap = doc(client)["settings"]["editing_profile"]
    assert snap["source_id"] == "entrevista" and snap["edited"] is False
    assert snap["profile"]["analysis"]["preset"] == "conservative"
    client.post("/api/project/undo", headers=H)
    assert doc(client)["settings"].get("editing_profile") is None  # un solo paso deshace perfil, formato y estilo


def test_the_project_profile_is_a_copy_and_editing_it_marks_it_as_edited(client, project):
    client.post("/api/project/profile", json={"profile_id": "entrevista"}, headers=H)
    r = client.patch("/api/project/profile", json={"section": "audio", "values": {"duck_db": -22}}, headers=H)
    assert r.status_code == 200, r.text
    snap = doc(client)["settings"]["editing_profile"]
    assert snap["edited"] is True and snap["profile"]["audio"]["duck_db"] == -22
    assert (
        next(p for p in client.get("/api/profiles", headers=H).json()["profiles"] if p["id"] == "entrevista")["audio"][
            "duck_db"
        ]
        == -16
    )
    bad = client.patch("/api/project/profile", json={"section": "audio", "values": {"duck_db": "mucho"}}, headers=H)
    assert bad.status_code == 400
    reset = client.post("/api/project/profile/reset", headers=H)
    assert reset.status_code == 200 and doc(client)["settings"]["editing_profile"]["profile"]["audio"]["duck_db"] == -16


def test_user_profiles_can_be_created_changed_and_deleted_but_builtin_ones_cannot(client, project):
    base = next(p for p in client.get("/api/profiles", headers=H).json()["profiles"] if p["id"] == "vlog")
    mine = {k: v for k, v in base.items() if k not in ("builtin", "problems")}
    mine.update(id="mi-canal-test", name="Mi canal (prueba)")
    try:
        r = client.post("/api/profiles", json={"profile": mine}, headers=H)
        assert r.status_code == 200 and r.json()["builtin"] is False
        client.post("/api/project/profile", json={"profile_id": "mi-canal-test"}, headers=H)
        mine["tone"] = "Cambiado después de aplicarlo"
        client.post("/api/profiles", json={"profile": mine}, headers=H)
        # el proyecto conserva la instantánea de cuando se aplicó
        assert doc(client)["settings"]["editing_profile"]["profile"]["tone"] != "Cambiado después de aplicarlo"
        assert client.delete("/api/profiles/vlog", headers=H).status_code == 400
        # guardar como perfil propio la copia del proyecto
        saved = client.post("/api/project/profile/save", json={"name": "Copia del proyecto test"}, headers=H)
        assert saved.status_code == 200 and saved.json()["based_on"] == "mi-canal-test"
        client.delete(f"/api/profiles/{saved.json()['id']}", headers=H)
    finally:
        client.delete("/api/profiles/mi-canal-test", headers=H)
    assert "mi-canal-test" not in [p["id"] for p in client.get("/api/profiles", headers=H).json()["profiles"]]


def test_an_invalid_profile_is_rejected_with_a_clear_message(client):
    r = client.post("/api/profiles", json={"profile": {"name": "Roto", "audio": {"duck_db": "x"}}}, headers=H)
    assert r.status_code == 400 and r.json()["code"] == "profile.invalid"


# ---- Memoria -------------------------------------------------------------------------------------------------------------------


def rule(client, **body):
    r = client.post("/api/memory/rules", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_rules_are_markdown_files_that_survive_a_restart(tmp_path):
    with TestClient(make_app(tmp_path)) as c:
        made = rule(c, scope="global", kind="setting", key="audio.duck_db", value=-20)
        rule(c, scope="global", kind="instruction", text="Evita el tono demasiado formal.")
    files = list((tmp_path / "memory" / "global").glob("r-*.md"))
    assert len(files) == 2 and "audio.duck_db" in "".join(f.read_text(encoding="utf-8") for f in files)
    with TestClient(make_app(tmp_path)) as c2:  # reinicio
        rules = c2.get("/api/memory/rules", headers=H).json()["rules"]
        assert {r["id"] for r in rules} >= {made["id"]}
        eff = c2.get("/api/memory/effective", headers=H).json()
        assert (
            eff["settings"]["audio.duck_db"]["value"] == -20 and eff["settings"]["audio.duck_db"]["source"] == "global"
        )
        assert [i["text"] for i in eff["instructions"]] == ["Evita el tono demasiado formal."]


def test_hand_edited_markdown_is_picked_up_and_broken_files_are_listed_as_problems(tmp_path):
    with TestClient(make_app(tmp_path)) as c:
        made = rule(c, scope="global", kind="setting", key="audio.duck_db", value=-20)
        path = tmp_path / "memory" / "global" / f"{made['id']}.md"
        path.write_text(path.read_text(encoding="utf-8").replace("value: -20", "value: -25"), encoding="utf-8")
        assert c.get("/api/memory/effective", headers=H).json()["settings"]["audio.duck_db"]["value"] == -25
        (tmp_path / "memory" / "global" / "r-roto0001.md").write_text("esto no es una regla", encoding="utf-8")
        listing = c.get("/api/memory/rules", headers=H).json()
        assert any("r-roto0001" in p["path"] for p in listing["problems"]) and len(listing["rules"]) == 1
        path.unlink()  # borrar el archivo borra la regla
        assert c.get("/api/memory/rules", headers=H).json()["rules"] == []


def test_scopes_override_each_other_in_order_and_channel_rules_follow_the_project_channel(client, project):
    rule(client, scope="global", kind="setting", key="audio.duck_db", value=-14)
    rule(client, scope="channel", scope_key="mi-canal", kind="setting", key="audio.duck_db", value=-18)
    eff = client.get("/api/memory/effective", headers=H).json()["settings"]["audio.duck_db"]
    assert eff["value"] == -14 and eff["source"] == "global"  # el proyecto no tiene canal
    edit(client, op="settings.update", channel="mi-canal")
    eff = client.get("/api/memory/effective", headers=H).json()["settings"]["audio.duck_db"]
    assert eff["value"] == -18 and eff["source"] == "channel"
    rule(client, scope="project", kind="setting", key="audio.duck_db", value=-24)  # se queda con el proyecto abierto
    eff = client.get("/api/memory/effective", headers=H).json()["settings"]["audio.duck_db"]
    assert eff["value"] == -24 and eff["source"] == "project"
    assert client.get("/api/ai/status", headers=H).json()["defaults"]["audio.duck_db"] == -24


def test_experimental_rules_only_count_when_experiments_are_enabled(client):
    rule(client, scope="experimental", kind="setting", key="analysis.min_pause_s", value=0.6)
    assert "analysis.min_pause_s" not in client.get("/api/memory/effective", headers=H).json()["settings"]
    client.post("/api/memory/experiments", json={"enabled": True}, headers=H)
    assert client.get("/api/memory/effective", headers=H).json()["settings"]["analysis.min_pause_s"]["value"] == 0.6


def test_repeated_corrections_propose_a_rule_that_is_never_active_until_the_user_approves(client, project):
    for n in range(2):
        r = client.post("/api/memory/corrections", json={"kind": "reject:ai_cut", "key": "filler:este"}, headers=H)
        assert r.json()["proposed"] == [], n  # con 2 todavía no se propone nada
    r = client.post("/api/memory/corrections", json={"kind": "reject:ai_cut", "key": "filler:este"}, headers=H)
    proposed = r.json()["proposed"]
    assert len(proposed) == 1 and proposed[0]["status"] == "proposed" and proposed[0]["source"] == "learned"
    assert proposed[0]["value"] == ["este"] and proposed[0]["evidence"]["count"] == 3
    assert "analysis.keep_fillers" not in client.get("/api/memory/effective", headers=H).json()["settings"]
    rid = proposed[0]["id"]
    ok = client.post(f"/api/memory/rules/{rid}/status", json={"status": "active", "scope": "global"}, headers=H)
    assert ok.status_code == 200 and ok.json()["approved"]
    assert client.get("/api/memory/effective", headers=H).json()["settings"]["analysis.keep_fillers"]["value"] == [
        "este"
    ]
    client.delete(f"/api/memory/rules/{rid}", headers=H)
    assert "analysis.keep_fillers" not in client.get("/api/memory/effective", headers=H).json()["settings"]


def test_a_rejected_proposal_is_not_proposed_again(client):
    for _ in range(3):
        proposed = client.post(
            "/api/memory/corrections", json={"kind": "reject:graphic", "key": "steps"}, headers=H
        ).json()["proposed"]
    rid = proposed[0]["id"]
    client.post(f"/api/memory/rules/{rid}/status", json={"status": "rejected"}, headers=H)
    for _ in range(4):
        again = client.post(
            "/api/memory/corrections", json={"kind": "reject:graphic", "key": "steps"}, headers=H
        ).json()["proposed"]
    assert again == []


def test_invalid_rules_are_refused_with_a_message(client):
    r = client.post(
        "/api/memory/rules", json={"scope": "global", "kind": "setting", "key": "audio.duck_db", "value": 5}, headers=H
    )
    assert r.status_code == 400 and "entre" in r.json()["user_message"]
    r = client.post(
        "/api/memory/rules", json={"scope": "global", "kind": "setting", "key": "no.existe", "value": 1}, headers=H
    )
    assert r.status_code == 400


def test_the_profile_values_sit_between_project_and_channel_rules(client, project):
    client.post("/api/project/profile", json={"profile_id": "entrevista"}, headers=H)  # duck_db -16
    eff = client.get("/api/memory/effective", headers=H).json()["settings"]["audio.duck_db"]
    assert eff["value"] == -16 and eff["source"] == "profile"
    rule(client, scope="global", kind="setting", key="audio.duck_db", value=-30)
    assert client.get("/api/memory/effective", headers=H).json()["settings"]["audio.duck_db"]["source"] == "profile"
    rule(client, scope="project", kind="setting", key="audio.duck_db", value=-12)
    assert client.get("/api/memory/effective", headers=H).json()["settings"]["audio.duck_db"]["value"] == -12


# ---- Feedback -----------------------------------------------------------------------------------------------------------------


def test_a_comment_becomes_a_proposal_without_touching_the_project(client, project):
    cid = add_comment(client, "Baja la música", 2.0, "audio")
    before = doc(client)
    [p] = interpret(client)
    assert p["comment_id"] == cid and p["interpretation"]["intent"] == "volume" and p["status"] == "proposed"
    assert p["ops"][0]["op"] == "clip.update" and not p["needs_confirmation"]
    assert doc(client)["timeline"] == before["timeline"]  # solo propone
    assert comment(client, cid)["status"] == "pending"


def test_applying_records_status_and_result_in_the_comment_and_one_undo_reverts_everything(client, project):
    cid = add_comment(client, "Baja la música", 2.0, "audio")
    [p] = interpret(client)
    r = client.post("/api/feedback/apply", json={"proposal_ids": [p["id"]]}, headers=H)
    assert r.status_code == 200, r.text
    c = comment(client, cid)
    assert (
        c["status"] == "accepted"
        and c["result"].startswith("Aplicado:")
        and c["type"] == "audio"
        and c["project_version"] >= 1
    )
    music = next(t for t in doc(client)["timeline"]["tracks"] if t["kind"] == "music")["clips"][0]
    assert music["params"]["volume_db"] == -4
    # revertir: un solo paso, el comentario vuelve a pendiente
    rv = client.post(f"/api/feedback/proposals/{p['id']}/revert", headers=H)
    assert rv.status_code == 200, rv.text
    music = next(t for t in doc(client)["timeline"]["tracks"] if t["kind"] == "music")["clips"][0]
    assert (music.get("params") or {}).get("volume_db") in (None, 0)
    assert comment(client, cid)["status"] == "pending"
    got = client.get("/api/feedback/proposals", headers=H).json()["proposals"][0]
    assert got["status"] == "reverted"


def test_destructive_or_multi_track_changes_need_explicit_confirmation(client, project):
    add_comment(client, "Quita esta frase", 1.0)
    [p] = interpret(client)
    assert p["needs_confirmation"] and p["flags"]["destructive"] and p["flags"]["multi_track"]
    before = doc(client)
    r = client.post("/api/feedback/apply", json={"proposal_ids": [p["id"]]}, headers=H)
    assert r.status_code == 400 and r.json()["code"] == "feedback.needs_confirmation"
    assert doc(client)["timeline"] == before["timeline"]
    ok = client.post("/api/feedback/apply", json={"proposal_ids": [p["id"]], "confirmed": [p["id"]]}, headers=H)
    assert ok.status_code == 200 and ok.json()["state"]["document"]["timeline"] != before["timeline"]


def test_several_comments_apply_as_one_batch_and_revert_together(client, project):
    c1 = add_comment(client, "Baja la música", 2.0, "audio")
    c2 = add_comment(client, "Se ve muy oscuro", 3.0, "color")
    c3 = add_comment(client, 'Pon un título con "Gran estreno"', 5.0, "graphic")
    before = doc(client)
    ps = interpret(client)
    assert len(ps) == 3 and all(not p["needs_confirmation"] for p in ps), [p["confirm_reasons"] for p in ps]
    r = client.post("/api/feedback/apply", json={"proposal_ids": [p["id"] for p in ps]}, headers=H)
    assert r.status_code == 200, r.text
    after = doc(client)
    assert any(t["kind"] == "graphics" and t["clips"] for t in after["timeline"]["tracks"])
    assert {comment(client, c)["status"] for c in (c1, c2, c3)} == {"accepted"}
    # un único paso en el historial
    history = client.get("/api/project/history", headers=H).json()["history"]
    assert sum(1 for h in history if h["type"] == "feedback.apply") == 1
    client.post(f"/api/feedback/proposals/{ps[0]['id']}/revert", headers=H)
    assert doc(client)["timeline"] == before["timeline"]
    assert {comment(client, c)["status"] for c in (c1, c2, c3)} == {"pending"}


def test_revert_is_refused_when_there_are_later_changes(client, project):
    add_comment(client, "Baja la música", 2.0, "audio")
    [p] = interpret(client)
    client.post("/api/feedback/apply", json={"proposal_ids": [p["id"]]}, headers=H)
    edit(client, op="settings.update", channel="otro")
    r = client.post(f"/api/feedback/proposals/{p['id']}/revert", headers=H)
    assert r.status_code == 400 and r.json()["code"] == "feedback.later_changes"


def test_unrecognized_comments_without_a_model_become_notes_and_blocked_ones_cannot_be_applied(client, project):
    add_comment(client, "Me encanta cómo quedó", 1.0)
    add_comment(client, "Pon una transición", 3.0, "cut")  # no hay un corte entre clips pegados
    notes = interpret(client)
    by_text = {p["comment_text"]: p for p in notes}
    assert by_text["Me encanta cómo quedó"]["status"] == "note" and by_text["Me encanta cómo quedó"]["ops"] == []
    blocked = by_text["Pon una transición"]
    assert blocked["status"] == "blocked" and blocked["blocked_reason"]
    r = client.post("/api/feedback/apply", json={"proposal_ids": [blocked["id"]]}, headers=H)
    assert r.status_code == 400 and r.json()["code"] == "feedback.blocked"


def test_revising_a_proposal_replans_it_and_rejecting_marks_the_comment(client, project):
    cid = add_comment(client, "Quita 1 segundos", 1.0)
    [p] = interpret(client)
    revised = client.patch(f"/api/feedback/proposals/{p['id']}", json={"params": {"seconds": 0.5}}, headers=H).json()
    assert revised["id"] == p["id"] and revised["impact"]["removed_s"] == pytest.approx(0.5, abs=0.1)
    rej = client.post(f"/api/feedback/proposals/{p['id']}/reject", headers=H)
    assert rej.status_code == 200 and rej.json()["status"] == "rejected"
    c = comment(client, cid)
    assert c["status"] == "rejected" and c["result"]


def test_proposals_persist_with_the_project(tmp_path, media_files, music):
    with TestClient(make_app(tmp_path)) as c:
        c.post("/api/projects", json={"name": "Persistencia"}, headers=H)
        path = c.get("/api/project", headers=H).json()["path"]
        imp = c.post("/api/project/media/import", headers=H, json={"paths": [str(media_files["sync.mp4"])]}).json()
        edit(c, op="clip.add", media_id=imp["imported"][0]["id"], start=0, duration=8 * SEC)
        add_comment(c, "Se ve muy oscuro", 2.0, "color")
        [p] = interpret(c)
    with TestClient(make_app(tmp_path)) as c2:
        c2.post("/api/projects/open", json={"path": path}, headers=H)
        again = c2.get("/api/feedback/proposals", headers=H).json()["proposals"]
        assert [x["id"] for x in again] == [p["id"]]


def test_a_preview_export_is_queued_without_changing_the_project(client, project):
    add_comment(client, "Baja la música", 2.0, "audio")
    [p] = interpret(client)
    before = doc(client)
    r = client.post("/api/feedback/preview", json={"proposal_ids": [p["id"]]}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["type"] == "render.export" and doc(client) == before
    # Solo el tramo del comentario (3 s antes, 8 s después, recortado al montaje) y medio cupo de CPU: no espera
    # a que acabe otro trabajo pesado como separar hablantes.
    job = r.json()
    assert job["params"]["range"] == [0, 8 * SEC]
    assert job["resources"] in ({"cpu_heavy": 1}, {"cpu_heavy": 1, "gpu": 1})


# ---- Correcciones que alimentan la memoria ----------------------------------------------------------------------------------


def corrections(client):
    return client.get("/api/memory/corrections", headers=H).json()["corrections"]


def test_rejecting_graphic_suggestions_is_recorded_and_the_third_one_proposes_a_rule(client, project):
    ws = client.app.state.workspace
    items = [
        {
            "id": f"g{n}",
            "kind": "steps",
            "template": "builtin.graphics.process",
            "params": {},
            "start": n * SEC,
            "duration": 3 * SEC,
            "status": "proposed",
        }
        for n in range(3)
    ]
    ws.graphics._save({"items": items})
    for item in items:
        client.post(f"/api/ai/graphics/{item['id']}/reject", headers=H)
    client.post("/api/ai/graphics/g0/reject", headers=H)  # volver a rechazar lo mismo no cuenta otra vez
    assert [c["key"] for c in corrections(client)] == ["steps", "steps", "steps"]
    rules = client.get("/api/memory/rules?status=proposed", headers=H).json()["rules"]
    assert len(rules) == 1 and rules[0]["key"] == "graphics.disabled_kinds" and rules[0]["value"] == ["steps"]
    assert "graphics.disabled_kinds" not in client.get("/api/memory/effective", headers=H).json()["settings"]


def test_rejecting_filler_cuts_in_a_plan_is_recorded(client, project):
    ws = client.app.state.workspace
    ops = [
        {
            "id": f"o{n}",
            "op": "remove_range",
            "category": "filler",
            "status": "proposed",
            "params": {"kind": "este"},
            "source_ref": {"media_id": project[0], "start": n, "end": n + 1},
        }
        for n in range(3)
    ]
    ws.ai._save({"id": "plan1", "media_id": project[0], "operations": ops, "applied": None})
    client.patch("/api/ai/plans/plan1/status", json={"statuses": {o["id"]: "rejected" for o in ops}}, headers=H)
    assert [c["key"] for c in corrections(client)] == ["filler:este"] * 3
    proposed = client.get("/api/memory/rules?status=proposed", headers=H).json()["rules"]
    assert proposed[0]["key"] == "analysis.keep_fillers" and proposed[0]["value"] == ["este"]


def test_choosing_a_different_value_than_the_habitual_one_is_a_correction_and_the_same_one_is_not(client, project):
    memory = client.app.state.workspace.memory
    assert memory.note_choice("audio.duck_db", -14, -14) == []  # el valor de siempre
    for _ in range(3):
        proposed = memory.note_choice("audio.duck_db", -20, -14)
    assert (
        proposed
        and proposed[0]["key"] == "audio.duck_db"
        and proposed[0]["value"] == -20
        and proposed[0]["status"] == "proposed"
    )
    assert memory.value("audio.duck_db") is None  # propuesta, no activa


def test_active_memory_rules_fill_in_the_defaults_of_the_analysis_and_the_graphic_suggestions(client, project):
    rule(client, scope="global", kind="setting", key="analysis.preset", value="tight")
    rule(client, scope="global", kind="setting", key="analysis.keep_fillers", value=["este"])
    defaults = client.get("/api/ai/status", headers=H).json()["defaults"]
    assert defaults["analysis.preset"] == "tight" and defaults["analysis.keep_fillers"] == ["este"]


# ---- Con el modelo de lenguaje local real -----------------------------------------------------------------------------------


def llm_installed():
    root = Path(__file__).resolve().parents[2]
    return (root / "models" / "llm" / "qwen3-8b-q4km" / "install.json").is_file() and (
        root / "models" / "runtime"
    ).exists()


@pytest.mark.skipif(not llm_installed(), reason="El modelo de lenguaje y llama.cpp no están instalados")
def test_comments_the_rules_do_not_know_are_interpreted_by_the_real_local_model(client, project):
    if not client.get("/api/ai/status", headers=H).json()["llm"]["ready"]:
        pytest.skip("El modelo de lenguaje no está listo")
    voice = add_comment(client, "Dale un poco más de presencia a la voz, casi no se entiende", 2.0, "audio")
    vague = add_comment(client, "Esto no me convence del todo", 5.0)
    r = client.post("/api/feedback/interpret", json={"use_llm": True}, headers=H).json()
    assert r["proposals"] == [] and r["job"], r  # ninguna la reconocen las reglas: todo va al modelo en un trabajo
    deadline = time.monotonic() + 400
    while time.monotonic() < deadline:
        job = next(j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["id"] == r["job"]["id"])
        if job["status"] in ("done", "failed", "cancelled"):
            break
        time.sleep(1)
    assert job["status"] == "done", job
    by_comment = {p["comment_id"]: p for p in client.get("/api/feedback/proposals", headers=H).json()["proposals"]}
    assert set(by_comment) == {voice, vague}
    assert all(p["interpretation"]["source"] == "llm" for p in by_comment.values())
    assert by_comment[voice]["interpretation"]["intent"] in ("volume", "denoise"), by_comment[voice]["interpretation"]
    v = by_comment[vague]
    assert v["interpretation"]["intent"] == "none" or v["needs_confirmation"]  # lo dudoso nunca se aplica sin preguntar


def test_the_habitual_caption_style_becomes_the_project_style_on_first_transcription_only(client, project):
    rule(client, scope="global", kind="setting", key="captions.position", value="top")
    ws = client.app.state.workspace
    assert not doc(client).get("caption_style")
    ws.speech._apply_habitual_style()  # lo que hace el trabajo de transcripción al terminar la primera vez
    assert doc(client)["caption_style"]["position"] == "top"
    rule(client, scope="project", kind="setting", key="captions.position", value="middle")
    ws.speech._apply_habitual_style()  # el proyecto ya tiene estilo propio: no se toca
    assert doc(client)["caption_style"]["position"] == "top"
