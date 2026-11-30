import copy
import json
from pathlib import Path

from vedit_backend.plugins.registry import discover

BASE = {
    "schema_version": 1,
    "id": "x.effect.blur",
    "name": "Desenfoque",
    "version": "1.0.0",
    "type": "effect",
    "core_api": {"min": "1.0", "max_exclusive": "2.0"},
    "permissions": [],
    "config_schema": {
        "type": "object",
        "properties": {"sigma": {"type": "number", "minimum": 0.5, "maximum": 40, "default": 6}},
    },
    "entry": {"kind": "declarative", "ffmpeg_filter": "gblur=sigma={sigma}"},
}


def _write(base: Path, source: str, manifest: dict, folder: str | None = None) -> Path:
    path = base / source / (folder or manifest.get("id", "broken"))
    path.mkdir(parents=True)
    (path / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path


def _status(records, plugin_id):
    return next(r for r in records if r.id == plugin_id)


def test_builtin_crossfade_loads(root):
    records = discover(root / "plugins", available_capabilities={"filter.xfade"})
    rec = _status(records, "builtin.transition.crossfade")
    assert rec.status == "loaded", rec.errors


def test_builtin_crossfade_reports_missing_dependency(root):
    rec = _status(discover(root / "plugins", available_capabilities=set()), "builtin.transition.crossfade")
    assert rec.status == "missing_dependency"


def test_valid_declarative_plugin(tmp_path):
    _write(tmp_path, "user", BASE)
    assert _status(discover(tmp_path), "x.effect.blur").status == "loaded"


def test_schema_violation_rejected(tmp_path):
    bad = copy.deepcopy(BASE)
    bad["type"] = "virus"
    _write(tmp_path, "user", bad)
    rec = _status(discover(tmp_path), "x.effect.blur")
    assert rec.status == "rejected" and any("virus" in e for e in rec.errors)


def test_invalid_json_rejected(tmp_path):
    folder = tmp_path / "user" / "roto"
    folder.mkdir(parents=True)
    (folder / "plugin.json").write_text("{no es json", encoding="utf-8")
    assert _status(discover(tmp_path), "roto").status == "rejected"


def test_incompatible_core_api_rejected(tmp_path):
    bad = copy.deepcopy(BASE)
    bad["core_api"] = {"min": "2.0", "max_exclusive": "3.0"}
    _write(tmp_path, "user", bad)
    rec = _status(discover(tmp_path), "x.effect.blur")
    assert rec.status == "rejected" and "Incompatible" in rec.errors[0]


def test_declarative_plugin_cannot_request_network(tmp_path):
    bad = copy.deepcopy(BASE)
    bad["permissions"] = ["network"]
    _write(tmp_path, "user", bad)
    rec = _status(discover(tmp_path), "x.effect.blur")
    assert rec.status == "rejected"


def test_shader_outside_plugin_folder_rejected(tmp_path):
    (tmp_path / "secret.glsl").write_text("x")
    bad = copy.deepcopy(BASE)
    bad["entry"]["preview_shader"] = "../../secret.glsl"
    _write(tmp_path, "user", bad)
    assert _status(discover(tmp_path), "x.effect.blur").status == "rejected"


def test_user_code_plugin_needs_approval(tmp_path):
    code = copy.deepcopy(BASE)
    code.update(
        id="x.ai.summary",
        type="ai_tool",
        permissions=["fs.read:project"],
        entry={"kind": "python", "module": "summary.main"},
    )
    _write(tmp_path, "user", code)
    assert _status(discover(tmp_path), "x.ai.summary").status == "needs_approval"


def test_duplicate_id_rejected(tmp_path):
    _write(tmp_path, "builtin", BASE)
    _write(tmp_path, "user", BASE)
    records = [r for r in discover(tmp_path) if r.id == "x.effect.blur"]
    assert [r.status for r in records] == ["loaded", "rejected"]


def test_folder_must_match_id(tmp_path):
    _write(tmp_path, "user", BASE, folder="otro-nombre")
    rec = next(r for r in discover(tmp_path) if r.path.endswith("otro-nombre"))
    assert rec.status == "rejected"
