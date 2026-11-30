"""Atajos de teclado del usuario (Fase 11): solo los cambios respecto a los de fábrica, en `shortcuts.json` de la carpeta
de datos. La lista de acciones y sus teclas por defecto viven en la interfaz (`modules/editor/shortcuts.ts`); aquí solo se
comprueba la forma y se guarda de manera atómica."""

from __future__ import annotations

import json
import os
from pathlib import Path

from vedit_core.errors import VeditError

FILE = "shortcuts.json"
MAX_ACTIONS = 200
MAX_KEYS = 4
MAX_COMBO = 40


def load(data_root: Path) -> dict[str, list[str]]:
    """Cambios guardados (vacío si no hay o si el archivo está dañado: se usan los de fábrica)."""
    try:
        data = json.loads((data_root / FILE).read_text(encoding="utf-8"))
        validate(data)
        return data
    except (OSError, ValueError, VeditError):
        return {}


def validate(overrides: object) -> None:
    ok = (
        isinstance(overrides, dict)
        and len(overrides) <= MAX_ACTIONS
        and all(
            isinstance(k, str) and 0 < len(k) <= 60 and isinstance(v, list) and len(v) <= MAX_KEYS
            and all(isinstance(c, str) and 0 < len(c) <= MAX_COMBO for c in v)
            for k, v in overrides.items()
        )
    )  # fmt: skip
    if not ok:
        raise VeditError("shortcuts.bad", "Los atajos deben ser {acción: [hasta 4 combinaciones de teclas]}.")


def save(data_root: Path, overrides: dict[str, list[str]]) -> dict[str, list[str]]:
    validate(overrides)
    path = data_root / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(overrides, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return overrides
