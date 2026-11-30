"""Fase 8: empaquetado (instalador), arranque instalado y revisión de licencias al día."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from vedit_core.errors import VeditError
from vedit_engine.graphics.export import electron_command

ROOT = Path(__file__).resolve().parents[2]


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# ---- Arranque instalado -----------------------------------------------------------------------------------------------------


def test_installed_app_draws_graphics_with_its_own_executable(tmp_path, monkeypatch):
    exe = tmp_path / "Film-More-Cut.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("VEDIT_ELECTRON_EXE", str(exe))
    assert electron_command() == [str(exe)]  # instalado: el propio ejecutable, sin carpeta de app aparte
    monkeypatch.setenv("VEDIT_ELECTRON_EXE", str(tmp_path / "no-existe.exe"))
    with pytest.raises(VeditError) as exc:
        electron_command()
    assert exc.value.code == "scene.renderer_missing" and "Reinstala" in exc.value.user_message


def test_development_still_uses_the_electron_from_node_modules(monkeypatch):
    monkeypatch.delenv("VEDIT_ELECTRON_EXE", raising=False)
    try:
        cmd = electron_command()
    except VeditError as exc:
        assert exc.code == "scene.renderer_missing"  # sin compilar: el mensaje sigue siendo claro
    else:
        assert cmd[0].endswith("electron.exe") and len(cmd) == 2


# ---- Configuración del instalador -------------------------------------------------------------------------------------------


def test_installer_configuration_is_consistent():
    pkg = json.loads((ROOT / "app" / "desktop" / "package.json").read_text(encoding="utf-8"))
    build = pkg["build"]
    assert build["win"]["target"][0]["target"] == "nsis" and build["nsis"]["oneClick"] is False
    assert build["nsis"]["allowToChangeInstallationDirectory"] is True and build["nsis"]["perMachine"] is False
    assert build["extraFiles"] == [{"from": "../../build/stage/vedit", "to": "vedit"}]
    nsh = (ROOT / "app" / "desktop" / build["nsis"]["include"]).read_text(encoding="utf-8")
    removal = nsh.split("customRemoveFiles")[1].split("!macroend")[0]
    # desinstalar quita el programa pero nunca los datos del usuario
    for kept in ("projects", "models", "exports", "memory", "backups", "cache", "database"):
        assert f"vedit\\{kept}" not in removal, kept
    assert 'RMDir /r "$INSTDIR\\vedit"' not in removal and 'RMDir /r "$INSTDIR"' not in removal


def test_the_stage_script_ships_runtime_packages_and_no_dev_tools():
    stage = load_script("stage_installer")
    for needed in (
        "fastapi",
        "uvicorn",
        "numpy",
        "faster_whisper",
        "ctranslate2",
        "nvidia",
        "jsonschema",
        "psutil",
        "av",
    ):
        assert needed not in stage.DEV_ONLY
    for dev in ("pytest", "hypothesis", "ruff", "importlinter", "grimp"):
        assert dev in stage.DEV_ONLY


def test_the_backend_starts_from_the_bundled_layout_python_path(tmp_path):
    """El servicio importa vedit_* desde runtime/site-packages (sin el repositorio ni el entorno virtual)."""
    import subprocess

    site = tmp_path / "site"
    for pkg in ("engine", "ai", "backend"):
        for top in (ROOT / pkg / "src").iterdir():
            if top.is_dir():
                (site / top.name).parent.mkdir(parents=True, exist_ok=True)
                import shutil

                shutil.copytree(top, site / top.name, ignore=shutil.ignore_patterns("__pycache__"))
    code = "import vedit_core, vedit_engine, vedit_ai, vedit_backend.app as a; print(a.__file__)"
    env = {"PYTHONPATH": str(site), "PYTHONNOUSERSITE": "1", "VEDIT_ROOT": str(ROOT)}
    import os

    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env={**os.environ, **env}, timeout=120
    )
    assert out.returncode == 0, out.stderr[-500:]
    assert str(site) in out.stdout  # se importó la copia, no el código editable del repositorio


# ---- Licencias ----------------------------------------------------------------------------------------------------------------


def test_the_license_inventory_lists_every_package_the_installer_ships():
    gen = load_script("gen_licenses")
    inventory = (ROOT / "docs" / "licencias-inventario.md").read_text(encoding="utf-8")
    missing = [name for name, _v, _lic in gen.python_packages() if f"| {name} |" not in inventory]
    assert not missing, f"Regenera docs/licencias-inventario.md (scripts/gen_licenses.py): faltan {missing}"
    assert "sin declarar" not in inventory


def test_the_license_review_covers_the_components_with_obligations():
    text = (ROOT / "docs" / "LICENCIAS.md").read_text(encoding="utf-8")
    for word in ("FFmpeg", "GPL", "NVIDIA", "JASSUB", "OFL", "Whisper", "Qwen3", "SmartScreen"):
        assert word in text, word
    models = json.loads((ROOT / "config" / "models.json").read_text(encoding="utf-8"))
    for m in models["models"] if isinstance(models, dict) else models:
        assert m["license"].split(" ")[0].split(";")[0] in text, m["id"]
