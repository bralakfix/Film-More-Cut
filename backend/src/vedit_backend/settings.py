"""Configuración del servicio a partir de variables de entorno."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from vedit_core.paths import ProjectPaths, get_paths

DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8765
    # Token por sesión: Electron lo genera y lo pasa al backend y a la UI. Vacío = sin token (solo pruebas).
    token: str = ""
    paths: ProjectPaths = field(default_factory=get_paths)
    # Raíz de los datos (projects, cache, temp, database, backups). Por defecto, la del proyecto.
    data_dir: Path | None = None
    # Carpeta de modelos de IA. Por defecto la del proyecto (`models\`), aunque los datos vayan a otra carpeta.
    models_dir: Path | None = None

    @property
    def data_root(self) -> Path:
        return self.data_dir or self.paths.root

    @classmethod
    def from_env(cls, **overrides) -> Settings:
        values: dict = {
            "port": int(os.environ.get("VEDIT_PORT", 8765)),
            "token": os.environ.get("VEDIT_TOKEN", ""),
        }
        if os.environ.get("VEDIT_DATA_DIR"):
            values["data_dir"] = Path(os.environ["VEDIT_DATA_DIR"])
        if os.environ.get("VEDIT_MODELS_DIR"):
            values["models_dir"] = Path(os.environ["VEDIT_MODELS_DIR"])
        values.update(overrides)
        return cls(**values)
