"""Perfiles de edición (M15, parte de configuración): el «estilo de la casa» para un tipo de video.

Hay 10 perfiles incluidos (config/editing-profiles) y los que el usuario guarda (config/editing-profiles/user). Aplicar un
perfil a un proyecto guarda una INSTANTÁNEA en `settings.editing_profile`: editar el perfil después no cambia los proyectos
que ya lo usaron, y el proyecto puede ajustar su propia copia (queda marcada como «editada»).
"""

from __future__ import annotations

import copy
import json
import re
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

from vedit_core.errors import SchemaValidationError, VeditError
from vedit_core.schemas import validate

SECTIONS = ("canvas", "analysis", "captions", "audio", "export", "pacing", "graphics", "feedback")
_SLUG = re.compile(r"[^a-z0-9]+")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def slugify(name: str) -> str:
    text = unicodedata.normalize("NFD", name.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return _SLUG.sub("-", text).strip("-") or "perfil"


def validate_profile(data: object) -> None:
    try:
        validate("editing-profile", data)
    except SchemaValidationError as exc:
        raise VeditError("profile.invalid", "El perfil no es válido.", "; ".join(exc.errors[:5])) from exc


def check_references(
    profile: dict, *, caption_presets: set[str], export_profiles: set[str], transitions: set[str]
) -> list[str]:
    """Referencias del perfil que no existen (estilo de subtítulos, perfil de exportación, transición)."""
    problems: list[str] = []
    preset = (profile.get("captions") or {}).get("preset")
    if preset and preset not in caption_presets:
        problems.append(f"El estilo de subtítulos «{preset}» no existe.")
    export_id = (profile.get("export") or {}).get("profile_id")
    if export_id and export_id not in export_profiles:
        problems.append(f"El perfil de exportación «{export_id}» no existe.")
    transition = (profile.get("pacing") or {}).get("transition")
    if transition and transition["plugin"] not in transitions:
        problems.append(f"La transición «{transition['plugin']}» no está instalada.")
    return problems


def load_profiles(builtin_dir: Path, user_dir: Path | None = None) -> list[dict]:
    """Perfiles incluidos y del usuario. Un archivo inválido se omite sin tumbar al resto."""
    out: list[dict] = []
    for directory, builtin in ((builtin_dir, True), (user_dir, False)):
        if directory is None or not directory.is_dir():
            continue
        for file in sorted(directory.glob("*.json")):
            try:
                data = json.loads(file.read_text(encoding="utf-8-sig"))
                validate_profile(data)
            except (OSError, ValueError, VeditError):
                continue
            if any(p["id"] == data["id"] for p in out):
                continue  # un perfil del usuario no puede ocultar a uno incluido
            out.append({**data, "builtin": builtin})
    return out


def get_profile(profiles: list[dict], profile_id: str) -> dict:
    for p in profiles:
        if p["id"] == profile_id:
            return p
    raise VeditError("profile.unknown", "Ese perfil no existe.", profile_id)


def _clean(profile: dict) -> dict:
    return {k: copy.deepcopy(v) for k, v in profile.items() if k != "builtin"}


def make_snapshot(profile: dict, edited: bool = False) -> dict:
    """Copia del perfil para guardar en el proyecto (con de dónde salió y cuándo)."""
    data = _clean(profile)
    validate_profile(data)
    return {
        "source_id": profile["id"],
        "source_version": profile.get("version"),
        "applied_at": _now(),
        "edited": edited,
        "profile": data,
    }


def check_snapshot(snapshot: object) -> None:
    if snapshot is None:
        return
    if (
        not isinstance(snapshot, dict)
        or set(snapshot) - {"source_id", "source_version", "applied_at", "edited", "profile"}
        or not isinstance(snapshot.get("profile"), dict)
    ):
        raise VeditError("profile.invalid", "La instantánea del perfil no tiene el formato esperado.")
    validate_profile(snapshot["profile"])


def update_snapshot(snapshot: dict, section: str, values: dict) -> dict:
    """Instantánea con una sección cambiada (un valor `None` quita ese ajuste). Queda marcada como editada."""
    if section not in SECTIONS:
        raise VeditError("profile.bad_section", f"Sección de perfil desconocida: {section}.")
    new = copy.deepcopy(snapshot)
    current = new["profile"].setdefault(section, {})
    for key, value in values.items():
        if value is None:
            current.pop(key, None)
        else:
            current[key] = value
    validate_profile(new["profile"])
    new["edited"] = True
    return new


def save_user_profile(profile: dict, user_dir: Path, builtin_ids: set[str]) -> dict:
    """Guarda un perfil del usuario (nuevo o existente). El id sale del nombre si no se indica; no puede pisar uno incluido."""
    data = _clean(profile)
    data.setdefault("schema_version", 1)
    data["id"] = data.get("id") or slugify(data.get("name", "perfil"))
    data.setdefault("version", "1.0.0")
    if data["id"] in builtin_ids:
        data["based_on"] = data.get("based_on") or data["id"]
        data["id"] = f"{data['id']}-mio"
    validate_profile(data)
    user_dir.mkdir(parents=True, exist_ok=True)
    path = user_dir / f"{data['id']}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return {**data, "builtin": False}


def delete_user_profile(profile_id: str, user_dir: Path) -> None:
    path = user_dir / f"{profile_id}.json"
    if not path.is_file():
        raise VeditError("profile.unknown", "Ese perfil del usuario no existe.", profile_id)
    path.unlink()


def effective(snapshot: dict | None, section: str) -> dict:
    """Ajustes de una sección del perfil aplicado al proyecto ({} si no hay perfil)."""
    if not snapshot:
        return {}
    return dict((snapshot["profile"].get(section)) or {})
