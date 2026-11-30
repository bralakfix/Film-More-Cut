"""Registro de plugins (M19): descubre plugins en plugins/builtin y plugins/user, valida su manifiesto contra el esquema,
comprueba compatibilidad con el API del núcleo, permisos y dependencias.

Un plugin declarativo (efecto, transición, plantilla de gráficos) es solo datos: nunca ejecuta código. Sus plantillas de
filtros se comprueban contra una lista cerrada de filtros y contra los permisos que declara (ver `templates`). Un
plugin con código del usuario queda en «needs_approval» hasta que el usuario lo aprueba.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from vedit_core import CORE_API_VERSION
from vedit_core.errors import SchemaValidationError
from vedit_core.schemas import validate

from . import templates

PluginStatus = Literal["loaded", "needs_approval", "missing_dependency", "rejected"]

# Permisos que nunca se conceden a un plugin declarativo (no ejecuta código, no los necesita).
CODE_ONLY_PERMISSIONS = {"network", "gpu", "fs.write:exports"}
# Tipos que pueden pedir acceso a red (siempre con aprobación explícita del usuario).
NETWORK_TYPES = {"ai_tool", "exporter"}
# Tipos cuyo comportamiento se declara con una plantilla de filtros de FFmpeg.
FILTER_TYPES = {"effect", "transition"}


@dataclass
class PluginRecord:
    id: str
    path: str
    source: Literal["builtin", "user"]
    status: PluginStatus
    manifest: dict | None = None
    errors: list[str] = field(default_factory=list)
    folder: Path | None = None

    @property
    def type(self) -> str | None:
        return (self.manifest or {}).get("type")

    @property
    def entry(self) -> dict:
        return (self.manifest or {}).get("entry") or {}

    @property
    def config_schema(self) -> dict:
        return (self.manifest or {}).get("config_schema") or {}

    def read_file(self, relative: str) -> str:
        assert self.folder is not None
        return (self.folder / relative).read_text(encoding="utf-8")

    def to_dict(self) -> dict:
        m = self.manifest or {}
        return {
            "id": self.id,
            "path": self.path,
            "source": self.source,
            "status": self.status,
            "name": m.get("name"),
            "description": m.get("description"),
            "version": m.get("version"),
            "type": m.get("type"),
            "permissions": m.get("permissions", []),
            "config_schema": m.get("config_schema"),
            "preview": (m.get("entry") or {}).get("preview"),
            "alpha": bool((m.get("entry") or {}).get("alpha")),
            "errors": self.errors,
        }


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in text.split("."))


def _inside(folder: Path, relative: str) -> bool:
    target = (folder / relative).resolve()
    return target.is_file() and folder.resolve() in target.parents


def check(manifest: dict, folder: Path, source: str) -> tuple[PluginStatus, list[str]]:
    errors: list[str] = []
    api = manifest["core_api"]
    core = _version_tuple(CORE_API_VERSION)
    if not (_version_tuple(api["min"]) <= core < _version_tuple(api["max_exclusive"])):
        errors.append(
            f"Incompatible con el API del núcleo {CORE_API_VERSION} (requiere {api['min']}–<{api['max_exclusive']})."
        )

    entry = manifest["entry"]
    perms = list(manifest["permissions"])
    kind = manifest["type"]
    if entry["kind"] == "declarative":
        forbidden = set(perms) & CODE_ONLY_PERMISSIONS
        if forbidden:
            errors.append(f"Un plugin declarativo no puede pedir: {', '.join(sorted(forbidden))}.")
        for key in ("preview_shader", "scene"):
            if key in entry and not _inside(folder, entry[key]):
                errors.append(f"«{key}» apunta a un archivo inexistente o fuera del plugin: {entry[key]}")
        errors += templates.check_params_schema(
            manifest.get("config_schema"), perms, allow_text=kind == "graphics_template"
        )
        if kind in FILTER_TYPES:
            errors += templates.check_filter_template(
                entry.get("ffmpeg_filter", ""), kind, manifest.get("config_schema"), perms
            )
        elif kind == "graphics_template":
            if "scene" not in entry:
                errors.append("Una plantilla de gráficos debe declarar «scene».")
            elif _inside(folder, entry["scene"]):
                errors += _check_scene_template(folder / entry["scene"], manifest)
        elif kind in ("ai_tool", "exporter"):
            errors.append(f"Un plugin de tipo «{kind}» necesita código (entry.kind = python).")
    elif kind not in ("ai_tool", "exporter", "audio_processor"):
        errors.append(f"Un plugin de tipo «{kind}» no puede ejecutar código: debe ser declarativo.")
    if "network" in perms and kind not in NETWORK_TYPES:
        errors.append(f"El tipo «{kind}» no puede pedir acceso a red.")
    if folder.name != manifest["id"]:
        errors.append(f"La carpeta debe llamarse como el id ({manifest['id']}).")

    if errors:
        return "rejected", errors
    if entry["kind"] == "python" and source == "user":
        return "needs_approval", ["Plugin con código: requiere aprobación explícita del usuario."]
    return "loaded", []


def _check_scene_template(path: Path, manifest: dict) -> list[str]:
    """La escena de una plantilla debe ser JSON válido y solo usar parámetros declarados."""
    from ..graphics import template as scene_template  # importación diferida: graphics importa este paquete

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"La escena de la plantilla no es JSON válido: {exc}"]
    return scene_template.check_scene_template(data, manifest)


def discover(plugins_dir: Path, available_capabilities: set[str] | None = None) -> list[PluginRecord]:
    records: list[PluginRecord] = []
    for source in ("builtin", "user"):
        base = plugins_dir / source
        if not base.is_dir():
            continue
        for folder in sorted(p for p in base.iterdir() if p.is_dir()):
            manifest_path = folder / "plugin.json"
            if not manifest_path.is_file():
                continue
            rel = str(folder.relative_to(plugins_dir))
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                validate("plugin-manifest", manifest)
            except json.JSONDecodeError as exc:
                records.append(
                    PluginRecord(folder.name, rel, source, "rejected", errors=[f"JSON inválido: {exc}"], folder=folder)
                )
                continue
            except SchemaValidationError as exc:
                records.append(PluginRecord(folder.name, rel, source, "rejected", errors=exc.errors, folder=folder))
                continue
            status, errors = check(manifest, folder, source)
            records.append(PluginRecord(manifest["id"], rel, source, status, manifest, errors, folder))

    # Ids duplicados: el segundo se rechaza (los builtin se cargan primero y tienen prioridad).
    seen: set[str] = set()
    for rec in records:
        if rec.id in seen and rec.status != "rejected":
            rec.status, rec.errors = "rejected", [f"Id duplicado: {rec.id}"]
        seen.add(rec.id)

    # Dependencias: otros plugins cargados o capacidades disponibles.
    loaded = {r.id for r in records if r.status == "loaded"}
    provided = loaded | (available_capabilities or set())
    for rec in records:
        if rec.status != "loaded":
            continue
        missing = [d for d in (rec.manifest or {}).get("dependencies", []) if d not in provided]
        if missing and available_capabilities is not None:
            rec.status, rec.errors = "missing_dependency", [f"Falta: {', '.join(missing)}"]
    return records
