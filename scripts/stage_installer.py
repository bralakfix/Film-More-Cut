"""Prepara la carpeta `build/stage/vedit` que el instalador copia junto a la app de Electron.

Contiene todo lo que el servicio necesita sin el repositorio ni el entorno de desarrollo:
    runtime/python          Python 3.12 (el mismo de tools/python, sin pruebas ni Tk)
    runtime/site-packages   los paquetes del entorno (sin pytest, hypothesis, ruff ni import-linter) + el código de vedit_*
    tools/ffmpeg/bin        ffmpeg y ffprobe
    config, schemas, assets, plugins/builtin, app/ui/dist, docs
Los modelos de IA NO se incluyen: se descargan desde la app con la confirmación de licencia y tamaño de cada uno.
Tampoco las DLL de NVIDIA (site-packages/nvidia, unos 2 GB; ADR-0017): solo sirven con una tarjeta NVIDIA y se
descargan desde «Modelos de IA» como «Bibliotecas de NVIDIA para la GPU». Sin ellas la transcripción va por CPU.

Uso:  .\\.venv\\Scripts\\python.exe scripts\\stage_installer.py
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "build" / "stage" / "vedit"

DEV_ONLY = {
    "_pytest", "pytest", "pluggy", "iniconfig", "hypothesis", "sortedcontainers", "importlinter", "import_linter", "grimp",
    "ruff", "_virtualenv", "pip", "setuptools", "pkg_resources", "wheel",
}  # fmt: skip
# Paquete aparte (nvidia-cuda12-libs en config/models.json): carpeta `nvidia` y los dist-info nvidia_*.
NVIDIA_PREFIX = "nvidia"
PYTHON_SKIP_DIRS = {"test", "tests", "idlelib", "tkinter", "turtledemo", "lib2to3", "ensurepip", "__pycache__"}


def _dist_name(name: str) -> str:
    return name.split("-")[0].lower().replace("_", "-")


def _ignore_pycache(_dir: str, names: list[str]) -> set[str]:
    return {n for n in names if n == "__pycache__" or n.endswith(".pyc")}


def copy_tree(src: Path, dst: Path, skip: set[str] | None = None) -> None:
    skip = skip or set()
    shutil.copytree(
        src,
        dst,
        ignore=lambda d, names: _ignore_pycache(d, names) | {n for n in names if n in skip},
        dirs_exist_ok=True,
    )


def stage_python() -> None:
    base = next((ROOT / "tools" / "python").glob("cpython-3.12.*-windows-x86_64-none"), None)
    if base is None:
        sys.exit("No se encuentra tools/python (ejecuta scripts/setup.ps1).")
    dest = STAGE / "runtime" / "python"
    dest.mkdir(parents=True, exist_ok=True)
    for item in base.iterdir():
        if item.name in {"tcl", "include", "libs", "Scripts"}:
            continue
        if item.is_dir():
            copy_tree(item, dest / item.name, PYTHON_SKIP_DIRS if item.name == "Lib" else set())
        else:
            shutil.copy2(item, dest / item.name)
    # El paquete `site-packages` propio del Python base no se usa: los paquetes van en runtime/site-packages.
    shutil.rmtree(dest / "Lib" / "site-packages", ignore_errors=True)


def skipped(name: str) -> bool:
    """Lo de site-packages que no va al instalador: herramientas de desarrollo, el código propio (se copia aparte) y las
    DLL de NVIDIA (paquete descargable)."""
    base = name.split(".")[0].split("-")[0]
    if (
        name.endswith(".pth")
        or name == "__pycache__"
        or base.lower() in DEV_ONLY
        or base.lower() == NVIDIA_PREFIX
        or name.lower().startswith(NVIDIA_PREFIX + "_")
        or _dist_name(name) in {"vedit-ai", "vedit-engine", "vedit-backend"}
    ):
        return True
    return name.endswith(".dist-info") and _dist_name(name) in {d.replace("_", "-") for d in DEV_ONLY}


def stage_site_packages() -> None:
    sp = ROOT / ".venv" / "Lib" / "site-packages"
    dest = STAGE / "runtime" / "site-packages"
    dest.mkdir(parents=True, exist_ok=True)
    for item in sp.iterdir():
        name = item.name
        if skipped(name):
            continue
        if item.is_dir():
            copy_tree(item, dest / name)
        else:
            shutil.copy2(item, dest / name)
    # El código del proyecto (en desarrollo va como «editable»; aquí se copia).
    for pkg in ("engine", "ai", "backend"):
        for top in (ROOT / pkg / "src").iterdir():
            if top.is_dir() and not top.name.endswith(".egg-info"):
                copy_tree(top, dest / top.name)


def _sha256(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check_ffmpeg(src: Path) -> None:
    """El instalador lleva la compilación propia de FFmpeg (scripts/ffmpeg-editoria.json) con sus avisos de licencia y la
    nota de la fuente; si en tools/ffmpeg hay otro (p. ej. el anterior, activado con cambiar-ffmpeg.ps1), se detiene."""
    manifest = json.loads((ROOT / "scripts" / "ffmpeg-editoria.json").read_text(encoding="utf-8"))["editoria"]
    for exe, key in (("ffmpeg.exe", "ffmpeg_sha256"), ("ffprobe.exe", "ffprobe_sha256")):
        if _sha256(src / "bin" / exe) != manifest[key]:
            sys.exit(f"tools/ffmpeg/bin/{exe} no es la compilación propia {manifest['version']}: actívala con "
                     "scripts\\cambiar-ffmpeg.ps1 -Usar editoria antes de empaquetar.")  # fmt: skip
    for name in ("LICENSE.txt", "THIRD-PARTY-NOTICES.txt", "SOURCE.txt"):
        if not (src / name).is_file():
            sys.exit(
                f"Falta tools/ffmpeg/{name}: el instalador debe llevar la licencia, los avisos y la nota de la fuente."
            )


def stage_tools() -> None:
    src = ROOT / "tools" / "ffmpeg"
    check_ffmpeg(src)
    bin_dir = STAGE / "tools" / "ffmpeg" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for exe in ("ffmpeg.exe", "ffprobe.exe"):
        shutil.copy2(src / "bin" / exe, bin_dir / exe)
    # Licencia (GPL v3), avisos de las bibliotecas incluidas y dónde obtener la fuente correspondiente.
    for name in [p.name for p in src.glob("LICENSE*")] + ["THIRD-PARTY-NOTICES.txt", "SOURCE.txt"]:
        shutil.copy2(src / name, STAGE / "tools" / "ffmpeg" / name)


def stage_resources() -> None:
    for folder in ("schemas", "assets"):
        copy_tree(ROOT / folder, STAGE / folder)
    copy_tree(ROOT / "config", STAGE / "config", {"electron", "user"})
    for user in ("caption-styles", "color-presets", "editing-profiles"):
        (STAGE / "config" / user / "user").mkdir(parents=True, exist_ok=True)
    (STAGE / "plugins" / "user").mkdir(parents=True, exist_ok=True)
    copy_tree(ROOT / "plugins" / "builtin", STAGE / "plugins" / "builtin")
    dist = ROOT / "app" / "ui" / "dist"
    if not (dist / "index.html").is_file():
        sys.exit("Falta app/ui/dist: ejecuta «npm run build» antes.")
    copy_tree(dist, STAGE / "app" / "ui" / "dist")
    docs = STAGE / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    for name in (
        "INSTALACION.md",
        "GUIA_DE_USO.md",
        "LICENCIAS.md",
        "licencias-inventario.md",
        "MEMORIA_Y_PERFILES.md",
        "PLUGINS.md",
    ):
        if (ROOT / "docs" / name).is_file():
            shutil.copy2(ROOT / "docs" / name, docs / name)
    if (ROOT / "LICENSE").is_file():
        shutil.copy2(ROOT / "LICENSE", STAGE / "LICENSE")
        shutil.copy2(ROOT / "LICENSE", docs / "LICENSE.txt")
    version = json.loads((ROOT / "app" / "desktop" / "package.json").read_text(encoding="utf-8"))["version"]
    (STAGE / "VERSION").write_text(version + "\n", encoding="utf-8")


def size_mb(path: Path) -> float:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) / 2**20


def main() -> None:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    stage_python()
    stage_site_packages()
    stage_tools()
    stage_resources()
    print(f"Carpeta preparada: {STAGE}")
    for part in (
        "runtime/python",
        "runtime/site-packages",
        "tools",
        "config",
        "assets",
        "plugins",
        "app",
        "schemas",
        "docs",
    ):
        print(f"  {part:<24}{size_mb(STAGE / part):>9,.0f} MB")
    print(f"  {'TOTAL':<24}{size_mb(STAGE):>9,.0f} MB")


if __name__ == "__main__":
    main()
