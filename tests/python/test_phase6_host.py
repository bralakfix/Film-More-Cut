"""Fase 6: ejecución aislada de plugins con código (aprobación, permisos, tiempo, memoria y procesos)."""

import json
import sys
import time

import pytest

from vedit_backend.plugins import host
from vedit_core.errors import VeditError
from vedit_engine.plugins import discover

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="El límite de memoria y de procesos usa Job Objects de Windows"
)

MANIFEST = {
    "schema_version": 1,
    "id": "x.ai.tool",
    "name": "Herramienta de prueba",
    "version": "1.0.0",
    "type": "ai_tool",
    "core_api": {"min": "1.0", "max_exclusive": "2.0"},
    "permissions": [],
    "entry": {"kind": "python", "module": "tool", "timeout_s": 10, "max_memory_mb": 256},
}

CODE = """
import json, os, socket, subprocess, sys, time

def run(payload, ctx):
    mode = payload.get("mode", "info")
    if mode == "info":
        return {"words": len(payload.get("text", "").split()), "project": ctx["project"], "cache": ctx["cache_dir"],
                "permissions": ctx["permissions"], "modules": sorted(m for m in sys.modules if m.startswith("vedit"))}
    if mode == "sleep":
        time.sleep(60)
    if mode == "memory":
        blob = bytearray(600 * 1024 * 1024)
        return {"size": len(blob)}
    if mode == "spawn":
        subprocess.run(["cmd", "/c", "echo", "hola"], check=True)
        return {"spawned": True}
    if mode == "network":
        try:
            socket.create_connection(("127.0.0.1", 9), timeout=1)
            return {"blocked": False}
        except PermissionError:
            return {"blocked": True}
        except OSError:
            return {"blocked": False}
    if mode == "write_cache":
        with open(os.path.join(ctx["cache_dir"], "x.txt"), "w") as f:
            f.write("ok")
        return {"wrote": True}
    if mode == "garbage":
        print("no es json", flush=True)
        os._exit(0)
    if mode == "crash":
        raise RuntimeError("fallo a propósito")
"""


def make(tmp_path, permissions=None, **entry):
    manifest = json.loads(json.dumps(MANIFEST))
    manifest["permissions"] = permissions or []
    manifest["entry"].update(entry)
    folder = tmp_path / "plugins" / "user" / manifest["id"]
    folder.mkdir(parents=True)
    (folder / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "tool.py").write_text(CODE, encoding="utf-8")
    rec = next(r for r in discover(tmp_path / "plugins") if r.id == manifest["id"])
    return rec, host.Approvals(tmp_path / "approvals.json")


def run(tmp_path, payload, approve=True, **kw):
    rec, approvals = make(tmp_path, **kw.pop("manifest", {}))
    if approve:
        approvals.approve(rec)
    return host.run_plugin(rec, approvals, payload, **kw), rec, approvals


def test_a_code_plugin_needs_the_users_approval_before_it_runs(tmp_path):
    rec, approvals = make(tmp_path)
    assert rec.status == "needs_approval"
    with pytest.raises(VeditError) as exc:
        host.run_plugin(rec, approvals, {"text": "a b c"})
    assert exc.value.code == "plugins.not_approved"
    approvals.approve(rec)
    assert host.run_plugin(rec, approvals, {"text": "a b c"})["words"] == 3
    approvals.revoke(rec.id)
    with pytest.raises(VeditError):
        host.run_plugin(rec, approvals, {})


def test_changing_the_code_invalidates_the_approval(tmp_path):
    rec, approvals = make(tmp_path)
    approvals.approve(rec)
    assert approvals.is_approved(rec)
    (rec.folder / "tool.py").write_text(CODE + "\n# cambiado\n", encoding="utf-8")
    assert not approvals.is_approved(rec)
    with pytest.raises(VeditError):
        host.run_plugin(rec, approvals, {})


def test_the_plugin_runs_isolated_from_the_editor_packages(tmp_path):
    result, _, _ = run(tmp_path, {"text": "uno dos"})
    assert result["modules"] == [] and result["project"] is None and result["cache"] is None


def test_the_project_is_only_handed_over_with_the_read_permission(tmp_path):
    doc = {"id": "p1", "name": "Mi proyecto"}
    without, _, _ = run(tmp_path / "a", {}, project=doc)
    assert without["project"] is None
    with_perm, _, _ = run(tmp_path / "b", {}, project=doc, manifest={"permissions": ["fs.read:project"]})
    assert with_perm["project"] == doc and with_perm["permissions"] == ["fs.read:project"]


def test_a_cache_folder_exists_only_with_the_write_permission(tmp_path):
    result, _, _ = run(tmp_path / "a", {"mode": "write_cache"}, manifest={"permissions": ["fs.write:cache"]})
    assert result == {"wrote": True}
    with pytest.raises(VeditError) as exc:
        run(tmp_path / "b", {"mode": "write_cache"})
    assert exc.value.code == "plugins.failed"


def test_a_plugin_that_runs_too_long_is_killed(tmp_path):
    t0 = time.monotonic()
    with pytest.raises(VeditError) as exc:
        run(tmp_path, {"mode": "sleep"}, manifest={"timeout_s": 1})
    assert exc.value.code == "plugins.timeout" and time.monotonic() - t0 < 8


def test_a_plugin_that_uses_too_much_memory_is_stopped(tmp_path):
    with pytest.raises(VeditError) as exc:
        run(tmp_path, {"mode": "memory"}, manifest={"max_memory_mb": 128})
    assert exc.value.code == "plugins.failed"


def test_a_plugin_cannot_start_other_processes(tmp_path):
    with pytest.raises(VeditError) as exc:
        run(tmp_path, {"mode": "spawn"})
    assert exc.value.code == "plugins.failed"


def test_network_is_blocked_unless_the_plugin_declared_it(tmp_path):
    result, _, _ = run(tmp_path, {"mode": "network"})
    assert result == {"blocked": True}
    granted, _, _ = run(tmp_path / "net", {"mode": "network"}, manifest={"permissions": ["network"]})
    assert granted == {"blocked": False}  # con el permiso, el intento llega a la red (aquí el puerto está cerrado)


def test_failures_and_garbage_output_become_clear_errors(tmp_path):
    with pytest.raises(VeditError) as exc:
        run(tmp_path / "a", {"mode": "crash"})
    assert exc.value.code == "plugins.failed" and "fallo a propósito" in exc.value.user_message
    with pytest.raises(VeditError) as exc:
        run(tmp_path / "b", {"mode": "garbage"})
    assert exc.value.code == "plugins.bad_output"


def test_declarative_plugins_are_not_runnable_as_code(tmp_path, root):
    rec = next(r for r in discover(root / "plugins") if r.id == "builtin.effect.blur")
    with pytest.raises(VeditError) as exc:
        host.run_plugin(rec, host.Approvals(tmp_path / "a.json"), {})
    assert exc.value.code == "plugins.not_runnable"
