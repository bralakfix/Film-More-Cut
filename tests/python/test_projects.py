"""Proyectos .vedit: crear, reabrir, deshacer/rehacer, recuperación, copias y migraciones."""

import json
import sqlite3
import subprocess
import sys

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from vedit_backend.projects import migrations
from vedit_backend.projects.store import Project, slugify
from vedit_core.errors import VeditError
from vedit_core.jsonpatch import PatchError, apply_patch


def _media(i: int) -> dict:
    return {
        "id": f"m{i}",
        "path": f"D:/videos/{i}.mp4",
        "kind": "video",
        "fingerprint": f"fp{i}",
        "duration": 705_600_000 * (i + 1),
        "origin": "user",
    }


def _add_media(p: Project, i: int) -> None:
    p.apply("media.add", f"Importar {i}", [{"op": "add", "path": "/media/-", "value": _media(i)}])


# ---- JSON Patch ---------------------------------------------------------------------------------


def test_patch_inverse_restores_document():
    doc = {"a": [1, 2, 3], "b": {"c": 1}}
    patch = [
        {"op": "add", "path": "/a/-", "value": 4},
        {"op": "remove", "path": "/a/0"},
        {"op": "replace", "path": "/b/c", "value": 9},
        {"op": "add", "path": "/b/new", "value": {"x": 1}},
        {"op": "add", "path": "/b/c", "value": 10},
    ]
    new, inverse = apply_patch(doc, patch)
    assert new == {"a": [2, 3, 4], "b": {"c": 10, "new": {"x": 1}}}
    restored, _ = apply_patch(new, inverse)
    assert restored == doc
    assert doc == {"a": [1, 2, 3], "b": {"c": 1}}, "el original no se modifica"


@pytest.mark.parametrize(
    "patch",
    [
        [{"op": "remove", "path": "/a/9"}],
        [{"op": "replace", "path": "/missing", "value": 1}],
        [{"op": "add", "path": "", "value": 1}],
        [{"op": "move", "path": "/a/0"}],
    ],
)
def test_patch_errors(patch):
    with pytest.raises(PatchError):
        apply_patch({"a": [1]}, patch)


# ---- Proyectos ----------------------------------------------------------------------------------


def test_create_and_reopen_identical(tmp_path):
    p = Project.create(tmp_path, "Mi Video: Tutorial ñandú")
    assert p.path.name == "mi-video-tutorial-nandu.vedit"
    _add_media(p, 0)
    _add_media(p, 1)
    doc = p.document
    p.close()
    reopened = Project.open(p.path)
    assert reopened.document == doc
    assert reopened.version == 2
    assert [h["label"] for h in reopened.history()] == ["Importar 1", "Importar 0"]
    reopened.close()


def test_same_name_gets_new_folder(tmp_path):
    a = Project.create(tmp_path, "Demo")
    b = Project.create(tmp_path, "Demo")
    assert a.path != b.path and b.path.parent.name == "demo-2"


def test_empty_name_rejected(tmp_path):
    with pytest.raises(VeditError):
        Project.create(tmp_path, "   ")


def test_undo_redo_and_redo_discarded_by_new_op(tmp_path):
    p = Project.create(tmp_path, "U")
    base = p.document
    _add_media(p, 0)
    after_one = p.document
    _add_media(p, 1)
    assert p.undo()["label"] == "Importar 1"
    assert p.document == after_one
    assert p.undo()["label"] == "Importar 0"
    assert p.document == base
    assert p.undo() is None
    assert p.redo()["label"] == "Importar 0"
    assert p.document == after_one
    _add_media(p, 2)  # descarta el rehacer pendiente ("Importar 1")
    assert p.redo() is None
    assert [m["id"] for m in p.document["media"]] == ["m0", "m2"]
    p.close()
    assert [m["id"] for m in Project.open(p.path).document["media"]] == ["m0", "m2"]


@settings(max_examples=25, deadline=None)
@given(ops=st.lists(st.integers(min_value=0, max_value=50), min_size=1, max_size=12))
def test_undo_all_restores_initial_document(tmp_path_factory, ops):
    p = Project.create(tmp_path_factory.mktemp("prop"), "P")
    initial = p.document
    for i in ops:
        if p.document["media"] and i % 3 == 0:
            p.apply("media.remove", "Quitar", [{"op": "remove", "path": "/media/0"}])
        else:
            _add_media(p, i)
    while p.undo():
        pass
    assert p.document == initial
    p.close()


def test_invalid_operation_rejected_and_not_recorded(tmp_path):
    p = Project.create(tmp_path, "V")
    bad = dict(_media(0), kind="hologram")
    with pytest.raises(VeditError) as exc:
        p.apply("media.add", "malo", [{"op": "add", "path": "/media/-", "value": bad}])
    assert exc.value.code == "project.bad_operation"
    assert p.history() == [] and p.document["media"] == []


CRASH_SCRIPT = """
import sys, os
from pathlib import Path
from vedit_backend.projects.store import Project
p = Project.open(Path(sys.argv[1]))
for i in range(5):
    p.apply("media.add", f"op{i}", [{"op": "add", "path": "/media/-", "value": {
        "id": f"m{i}", "path": "x", "kind": "audio", "fingerprint": "f"}}])
os._exit(1)  # cierre brusco: sin close(), sin limpieza
"""


def test_crash_keeps_committed_operations(tmp_path):
    p = Project.create(tmp_path, "Crash")
    p.close()
    result = subprocess.run([sys.executable, "-c", CRASH_SCRIPT, str(p.path)], capture_output=True, text=True)
    assert result.returncode == 1, result.stderr
    reopened = Project.open(p.path)
    assert [m["id"] for m in reopened.document["media"]] == [f"m{i}" for i in range(5)]
    assert len(reopened.history()) == 5


def test_open_creates_rotating_backups(tmp_path):
    p = Project.create(tmp_path / "projects", "B")
    p.close()
    backups = tmp_path / "backups"
    for _ in range(12):
        Project.open(p.path, backups_dir=backups).close()
    files = sorted((backups / p.path.stem).glob("*.vedit"))
    assert len(files) == 10
    conn = sqlite3.connect(files[-1])
    assert json.loads(conn.execute("SELECT json FROM document").fetchone()[0])["name"] == "B"
    conn.close()


def test_corrupt_file_clear_error(tmp_path):
    bad = tmp_path / "x.vedit"
    bad.write_bytes(b"esto no es sqlite" * 100)
    with pytest.raises(VeditError) as exc:
        Project.open(bad)
    assert exc.value.code == "project.corrupt"


def test_migration_chain(tmp_path, monkeypatch):
    p = Project.create(tmp_path, "M")
    p.close()
    conn = sqlite3.connect(p.path)
    doc = json.loads(conn.execute("SELECT json FROM document").fetchone()[0])
    doc["schema_version"] = 0
    doc["titulo_viejo"] = doc.pop("name")  # formato "antiguo" ficticio
    conn.execute("UPDATE document SET json=?", (json.dumps(doc),))
    conn.commit()
    conn.close()

    def v0_to_v1(d):
        d["name"] = d.pop("titulo_viejo")
        return d

    monkeypatch.setitem(migrations.MIGRATIONS, 0, v0_to_v1)
    migrated = Project.open(p.path)
    assert migrated.document["name"] == "M" and migrated.document["schema_version"] == migrations.CURRENT_VERSION
    migrated.close()
    monkeypatch.delitem(migrations.MIGRATIONS, 0)
    assert Project.open(p.path).document["name"] == "M", "la migración se persistió"


def test_newer_project_rejected(tmp_path):
    p = Project.create(tmp_path, "N")
    p.close()
    conn = sqlite3.connect(p.path)
    doc = json.loads(conn.execute("SELECT json FROM document").fetchone()[0])
    doc["schema_version"] = 99
    conn.execute("UPDATE document SET json=?", (json.dumps(doc),))
    conn.commit()
    conn.close()
    with pytest.raises(VeditError) as exc:
        Project.open(p.path)
    assert exc.value.code == "project.too_new"


def test_slugify():
    assert slugify("  Ñoño & Cía. 2026 ") == "nono-cia-2026"
    assert slugify("???") == "proyecto"
