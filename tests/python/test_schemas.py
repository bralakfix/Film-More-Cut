import json

import pytest
from jsonschema import Draft202012Validator

from vedit_core.errors import SchemaValidationError
from vedit_core.schemas import get_schema, is_valid, schema_names, validate

EXPECTED = {
    "common",
    "capability",
    "plugin-manifest",
    "job",
    "project",
    "edit-plan",
    "modules",
    "color-preset",
    "scene",
}


def test_all_expected_schemas_present():
    assert EXPECTED <= set(schema_names())


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_schemas_are_valid_draft_2020_12(name):
    Draft202012Validator.check_schema(get_schema(name))


def _project():
    return {
        "schema_version": 4,
        "id": "p1",
        "name": "Prueba",
        "created_at": "2026-10-20T12:00:00+00:00",
        "settings": {"width": 1920, "height": 1080, "fps": {"num": 30000, "den": 1001}, "sample_rate": 48000},
        "media": [{"id": "m1", "path": "D:/x.mp4", "kind": "video", "fingerprint": "abc", "duration": 705600000}],
        "timeline": {
            "tracks": [
                {
                    "id": "v1",
                    "kind": "video",
                    "clips": [
                        {
                            "id": "c1",
                            "media_id": "m1",
                            "source_in": 0,
                            "timeline_start": 0,
                            "duration": 352800000,
                            "speed": {"num": 1, "den": 1},
                            "origin": "user",
                        }
                    ],
                }
            ]
        },
    }


def test_minimal_project_is_valid():
    validate("project", _project())


def test_project_rejects_negative_time_and_unknown_track_kind():
    doc = _project()
    doc["timeline"]["tracks"][0]["kind"] = "lasers"
    doc["timeline"]["tracks"][0]["clips"][0]["timeline_start"] = -1
    with pytest.raises(SchemaValidationError) as exc:
        validate("project", doc)
    joined = " ".join(exc.value.errors)
    assert "lasers" in joined and "-1" in joined


def test_project_rejects_float_time():
    doc = _project()
    doc["timeline"]["tracks"][0]["clips"][0]["duration"] = 1.5
    assert not is_valid("project", doc)


def test_edit_plan_requires_reason_and_confidence():
    plan = {
        "schema_version": 1,
        "id": "e1",
        "project_id": "p1",
        "created_at": "2026-10-20T12:00:00+00:00",
        "operations": [
            {
                "id": "o1",
                "op": "remove_range",
                "category": "silence",
                "source_ref": {"media_id": "m1", "start": 0, "end": 705600000},
                "reason": "Silencio de 1 s sin contenido",
                "confidence": 0.9,
                "origin": "ai_suggested",
                "status": "proposed",
            }
        ],
    }
    validate("edit-plan", plan)
    del plan["operations"][0]["reason"]
    plan["operations"][0]["confidence"] = 1.5
    with pytest.raises(SchemaValidationError) as exc:
        validate("edit-plan", plan)
    assert len(exc.value.errors) == 2


def test_modules_registry_is_consistent(root):
    data = json.loads((root / "config" / "modules.json").read_text(encoding="utf-8"))
    validate("modules", data)
    ids = [m["id"] for m in data["modules"]]
    assert ids == [f"M{i:02d}" for i in range(21)], "Deben existir M00..M20 en orden"
    graph = {m["id"]: m["depends_on"] for m in data["modules"]}
    for mid, deps in graph.items():
        assert mid not in deps
        assert set(deps) <= set(ids), f"{mid} depende de módulos inexistentes"

    # Sin ciclos (DFS).
    state: dict[str, int] = {}

    def visit(node: str) -> None:
        assert state.get(node) != 1, f"Ciclo de dependencias en {node}"
        if state.get(node) == 2:
            return
        state[node] = 1
        for dep in graph[node]:
            visit(dep)
        state[node] = 2

    for node in graph:
        visit(node)
