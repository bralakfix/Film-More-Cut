"""Rutas estándar del proyecto. Todo cuelga de la raíz (VEDIT_ROOT o detección automática)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def _detect_root() -> Path:
    env = os.environ.get("VEDIT_ROOT")
    if env:
        return Path(env).resolve()
    for parent in Path(__file__).resolve().parents:
        if (parent / "schemas").is_dir() and (parent / "pyproject.toml").is_file() and (parent / "engine").is_dir():
            return parent
    raise RuntimeError("No se encontró la raíz del proyecto; define VEDIT_ROOT.")


@dataclass(frozen=True)
class ProjectPaths:
    root: Path

    @property
    def tools(self) -> Path:
        return self.root / "tools"

    @property
    def schemas(self) -> Path:
        return self.root / "schemas"

    @property
    def assets(self) -> Path:
        return self.root / "assets"

    @property
    def config(self) -> Path:
        return self.root / "config"

    @property
    def plugins(self) -> Path:
        return self.root / "plugins"

    @property
    def models(self) -> Path:
        return self.root / "models"

    @property
    def cache(self) -> Path:
        return self.root / "cache"

    @property
    def temp(self) -> Path:
        return self.root / "temp"

    @property
    def logs(self) -> Path:
        return self.root / "logs"


@lru_cache(maxsize=1)
def get_paths() -> ProjectPaths:
    return ProjectPaths(_detect_root())
