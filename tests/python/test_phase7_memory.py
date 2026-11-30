"""Fase 7: memoria de estilo (reglas en Markdown, índice, resolución por ámbitos y aprendizaje que solo propone)."""

import pytest

from vedit_ai.memory import (
    MIN_COUNT,
    MemoryStore,
    Rule,
    consume_once,
    from_markdown,
    new_id,
    propose,
    resolve,
    to_markdown,
)
from vedit_core.errors import VeditError


@pytest.fixture
def store(tmp_path):
    s = MemoryStore(tmp_path / "memory")
    yield s
    s.close()


def setting(store, key, value, scope="global", scope_key=None, status="active"):
    return store.save(
        Rule(
            id=new_id(),
            scope=scope,
            scope_key=scope_key,
            status=status,
            kind="setting",
            key=key,
            value=value,
            title=key,
        )
    )


def test_markdown_round_trip_keeps_every_field():
    rule = Rule(
        id="r-abc12345", scope="channel", scope_key="mi-canal", status="active", kind="setting", key="analysis.keep_fillers",
        value=["este", "o sea"], title="Conservar muletillas", text="Línea uno.\n\nLínea dos con «comillas» y ñ.", source="learned",
        evidence={"count": 3, "projects": ["p1"]}, approved="2026-10-22T10:00:00+00:00",
    )  # fmt: skip
    back = from_markdown(to_markdown(rule))
    assert back.to_dict() == rule.to_dict()


@pytest.mark.parametrize(
    "text",
    [
        "sin cabecera",
        "---\nid: r-abc12345\nscope: global\n---\n# t",  # faltan campos
        "---\nid: r-abc12345\nscope: raro\nstatus: active\nkind: instruction\n---\n# t\n\ntexto",
        "---\nid: r-abc12345\nscope: global\nstatus: active\nkind: setting\nkey: audio.duck_db\nvalue: 99\n---\n# t",
        "---\nid: r-abc12345\nscope: global\nstatus: active\nkind: instruction\nextra: 1\n---\n# t\n\ntexto",
    ],
)
def test_invalid_files_are_refused_with_a_message(text):
    with pytest.raises(VeditError) as exc:
        from_markdown(text)
    assert exc.value.user_message


def test_the_index_follows_the_files_including_hand_edits_and_deletions(store):
    rule = setting(store, "audio.duck_db", -18)
    path = store.path_of(rule.id)
    path.write_text(path.read_text(encoding="utf-8").replace("value: -18", "value: -22"), encoding="utf-8")
    assert store.get(rule.id).value == -22
    path.unlink()
    assert store.list() == []
    # un archivo con el nombre equivocado no entra y se lista como problema
    other = setting(store, "audio.duck_db", -10)
    bad = store.path_of(other.id).with_name("r-otro0001.md")
    store.path_of(other.id).rename(bad)
    assert store.list() == [] and any("r-otro0001" in p["path"] for p in store.problems)


def test_a_new_store_on_the_same_folder_reads_the_same_rules(tmp_path):
    a = MemoryStore(tmp_path / "m")
    made = setting(a, "audio.duck_db", -18)
    a.close()
    b = MemoryStore(tmp_path / "m")
    try:
        assert [r.id for r in b.list()] == [made.id] and b.get(made.id).value == -18
    finally:
        b.close()


def test_changing_the_scope_moves_the_file(store):
    rule = setting(store, "audio.duck_db", -18)
    old = store.path_of(rule.id)
    rule.scope, rule.scope_key = "channel", "canal-a"
    store.save(rule)
    assert not old.exists() and store.path_of(rule.id).parent.name == "canal-a"


def test_precedence_once_then_project_then_profile_then_channel_then_experimental_then_global(store):
    profile = {"profile": {"audio": {"duck_db": -16}}}
    ctx = {"project_id": "p1", "channel": "c1", "profile": profile}
    setting(store, "audio.duck_db", -10)  # global
    assert resolve(store, **ctx).settings["audio.duck_db"]["source"] == "profile"  # el perfil gana al global
    ch = setting(store, "audio.duck_db", -18, "channel", "c1")
    assert resolve(store, **ctx).value("audio.duck_db") == -16  # el perfil gana al canal
    assert resolve(store, project_id="p1", channel="c1").value("audio.duck_db") == -18  # sin perfil, el canal
    setting(store, "audio.duck_db", -20, "experimental")
    assert (
        resolve(store, project_id="p1", channel="c1", experiments=True).value("audio.duck_db") == -18
    )  # el canal gana al experimento
    assert resolve(store, project_id="p1").value("audio.duck_db") == -10  # experimentos apagados: vale el global
    assert (
        resolve(store, project_id="p1", experiments=True).value("audio.duck_db") == -20
    )  # encendidos, ganan al global
    setting(store, "audio.duck_db", -24, "project", "p1")
    assert resolve(store, **ctx).value("audio.duck_db") == -24
    other_project = resolve(store, project_id="p2", channel="c1")
    assert other_project.value("audio.duck_db") == -18  # la regla de p1 no vale en p2
    once = setting(store, "audio.duck_db", -30, "once", "p1")
    eff = resolve(store, **ctx)
    assert eff.value("audio.duck_db") == -30 and eff.used_once == [once.id]
    consume_once(store, eff.used_once)
    assert store.get(once.id).status == "used" and resolve(store, **ctx).value("audio.duck_db") == -24
    assert ch.id  # la regla de canal sigue ahí


def test_list_settings_are_merged_across_scopes_and_inactive_rules_are_ignored(store):
    setting(store, "analysis.keep_fillers", ["este"])
    setting(store, "analysis.keep_fillers", ["o sea"], "channel", "c1")
    setting(store, "analysis.keep_fillers", ["pues"], status="disabled")
    setting(store, "analysis.keep_fillers", ["bueno"], status="proposed")
    assert resolve(store, channel="c1").value("analysis.keep_fillers") == ["este", "o sea"]
    assert resolve(store).value("analysis.keep_fillers") == ["este"]


def test_instructions_are_collected_most_specific_first(store):
    store.save(Rule(id=new_id(), scope="global", status="active", kind="instruction", title="g", text="Global."))
    store.save(
        Rule(
            id=new_id(),
            scope="project",
            scope_key="p1",
            status="active",
            kind="instruction",
            title="p",
            text="Proyecto.",
        )
    )
    assert [i["text"] for i in resolve(store, project_id="p1").instructions] == ["Proyecto.", "Global."]


def test_corrections_below_the_threshold_propose_nothing_and_proposals_are_never_active(store):
    for _ in range(MIN_COUNT - 1):
        store.record("reject:ai_cut", "filler:este", project_id="p1")
    assert propose(store) == []
    store.record("reject:ai_cut", "filler:este", project_id="p1")
    [rule] = propose(store)
    assert rule.status == "proposed" and rule.source == "learned" and rule.approved is None
    assert (rule.scope, rule.scope_key) == ("project", "p1")  # todo ocurrió en un proyecto: se sugiere ese ámbito
    assert resolve(store, project_id="p1").settings == {}  # propuesta ≠ activa
    assert propose(store) == []  # no se vuelve a proponer lo mismo


def test_the_suggested_scope_depends_on_where_the_corrections_happened(store):
    for project in ("p1", "p2", "p3"):
        store.record("reject:graphic", "steps", project_id=project, channel="canal-a")
    [by_channel] = propose(store)
    assert (by_channel.scope, by_channel.scope_key) == ("channel", "canal-a")
    for project, channel in (("p1", "a"), ("p2", "b"), ("p3", None)):
        store.record("reject:graphic", "compare", project_id=project, channel=channel)
    [general] = propose(store)
    assert general.scope == "global" and general.scope_key is None


def test_numeric_corrections_cluster_within_the_tolerance_and_use_the_average(store):
    for value in (-20.0, -19.6, -20.4):
        store.record("set:audio.duck_db", "value", value)
    store.record("set:audio.duck_db", "value", -10.0)  # otro valor: no cuenta para el grupo
    [rule] = propose(store)
    assert rule.key == "audio.duck_db" and rule.value == pytest.approx(-20.0) and rule.evidence["count"] == 3


def test_a_rejected_proposal_is_not_proposed_again_even_with_more_corrections(store):
    for _ in range(3):
        store.record("reject:graphic", "steps")
    [rule] = propose(store)
    store.set_status(rule.id, "rejected")
    for _ in range(5):
        store.record("reject:graphic", "steps")
    assert propose(store) == []


def test_approving_stamps_the_approval_and_makes_the_rule_count(store):
    for _ in range(3):
        store.record("reject:ai_cut", "filler:pues")
    [rule] = propose(store)
    active = store.set_status(rule.id, "active")
    assert active.approved and resolve(store).value("analysis.keep_fillers") == ["pues"]
