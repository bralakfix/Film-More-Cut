"""Inventario de licencias de lo que lleva el instalador (alimenta docs/LICENCIAS.md).

Uso:  .\\.venv\\Scripts\\python.exe scripts\\gen_licenses.py            # escribe docs/licencias-inventario.md
Lee los metadatos reales de los paquetes de Python instalados (los que el instalador copia), las dependencias de la
interfaz y los modelos del catálogo. Lo que no declara licencia queda marcado «sin declarar» para revisarlo a mano.
"""

from __future__ import annotations

import json
import re
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEV_ONLY = {"pytest", "pluggy", "iniconfig", "hypothesis", "sortedcontainers", "import-linter", "grimp", "ruff"}
OWN = {"vedit-ai", "vedit-engine", "vedit-backend", "claude-edicion"}

# Binarios de terceros que el paquete trae dentro y que sus metadatos no declaran (ver docs/LICENCIAS.md).
BUNDLED = {
    "av": "FFmpeg 9.0.2 (LGPL-3.0+) con x264 y x265 (GPL-2.0+) en av.libs",
    "opencv-contrib-python-headless": "FFmpeg (LGPL-2.1) en cv2",
}

CLASSIFIER = re.compile(r"^License :: (?:OSI Approved :: )?(.+)$")
SHORT = {
    "MIT License": "MIT", "Apache Software License": "Apache-2.0", "BSD License": "BSD", "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "GNU Lesser General Public License v2 or later (LGPLv2+)": "LGPL-2.0+", "GNU General Public License v3 (GPLv3)": "GPL-3.0",
    "ISC License (ISCL)": "ISC", "Python Software Foundation License": "PSF",
}  # fmt: skip


def license_of(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    expr = meta.get("License-Expression")
    if expr:
        return expr
    found = [SHORT.get(m.group(1), m.group(1)) for c in meta.get_all("Classifier") or [] if (m := CLASSIFIER.match(c))]
    if found:
        return " / ".join(dict.fromkeys(found))
    text = (meta.get("License") or "").strip().splitlines()
    first = text[0][:60] if text else ""
    return first if first and len(first) < 60 else ("sin declarar" if not first else first[:57] + "…")


def python_packages() -> list[tuple[str, str, str]]:
    rows = []
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        norm = name.lower().replace("_", "-") if name else ""
        if not norm or norm in DEV_ONLY | OWN or norm == "nvidia" or norm.startswith("nvidia-"):
            continue
        lic = license_of(dist)
        rows.append((name, dist.version, f"{lic}; lleva {BUNDLED[norm]}" if norm in BUNDLED else lic))
    return sorted(set(rows), key=lambda r: r[0].lower())


def ui_packages() -> list[tuple[str, str]]:
    ui_pkg = json.loads((ROOT / "app" / "ui" / "package.json").read_text(encoding="utf-8"))
    lock_path = ROOT / "package-lock.json"
    lock_pkgs = json.loads(lock_path.read_text(encoding="utf-8")).get("packages", {}) if lock_path.is_file() else {}
    queue = list(sorted(ui_pkg.get("dependencies", {})))
    seen: set[str] = set()
    rows: list[tuple[str, str]] = []
    while queue:
        name = queue.pop(0)
        if name in seen:
            continue
        seen.add(name)
        entry = lock_pkgs.get(f"node_modules/{name}") or {}
        for dep in entry.get("dependencies") or {}:
            if dep not in seen:
                queue.append(dep)
        pkg_file = ROOT / "node_modules" / name / "package.json"
        if pkg_file.is_file():
            meta = json.loads(pkg_file.read_text(encoding="utf-8"))
            lic = str(meta.get("license", entry.get("license", "sin declarar")))
            version = str(meta.get("version", entry.get("version", "")))
        else:
            lic = str(entry.get("license", "sin declarar"))
            version = str(entry.get("version", ""))
        rows.append((f"{name} {version}".strip(), lic))
    return sorted(rows, key=lambda r: r[0].lower())


def models() -> list[tuple[str, str, float]]:
    catalog = json.loads((ROOT / "config" / "models.json").read_text(encoding="utf-8"))
    items = catalog["models"] if isinstance(catalog, dict) else catalog
    return [(m["id"], m.get("license", "—"), m.get("download_bytes", 0) / 2**20) for m in items]


def main() -> None:
    out = ["<!-- Generado por scripts/gen_licenses.py: no editar a mano -->", ""]
    out += ["## Paquetes de Python que lleva el instalador", "", "| Paquete | Versión | Licencia |", "|---|---|---|"]
    out += [f"| {n} | {v} | {lic} |" for n, v, lic in python_packages()]
    out += [
        "",
        "## Paquetes de la interfaz (incluidos en el código empaquetado)",
        "",
        "| Paquete | Licencia |",
        "|---|---|",
    ]
    out += [f"| {n} | {lic} |" for n, lic in ui_packages()]
    out += [
        "",
        "## Modelos del catálogo (no se incluyen: se descargan con confirmación)",
        "",
        "| Modelo | Licencia | Descarga |",
        "|---|---|---|",
    ]
    out += [f"| {i} | {lic} | {mb:,.0f} MB |" for i, lic, mb in models()]
    target = ROOT / "docs" / "licencias-inventario.md"
    target.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{target} ({len(out)} líneas)")
    undeclared = [n for n, _v, lic in python_packages() if lic == "sin declarar"]
    if undeclared:
        print("Sin licencia declarada (revisar):", ", ".join(undeclared), file=sys.stderr)


if __name__ == "__main__":
    main()
