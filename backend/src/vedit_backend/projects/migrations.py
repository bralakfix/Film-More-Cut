"""Migraciones del documento de proyecto entre versiones de esquema.

Cada migración convierte la versión N en N+1. Al abrir un proyecto antiguo se aplican en
cadena; un proyecto de una versión más nueva que la app se rechaza sin tocarlo.
"""

from __future__ import annotations

from collections.abc import Callable

from vedit_core.errors import VeditError

CURRENT_VERSION = 4


def _v1_to_v2(doc: dict) -> dict:
    """La v2 añade el vínculo entre clips (`link`) y las transformaciones (rotación, volteo, recorte y anclaje), todo
    opcional: un documento v1 ya es válido en v2. Subir la versión impide que un editor antiguo abra (y estropee) un
    proyecto que usa esas funciones."""
    return doc


def _v2_to_v3(doc: dict) -> dict:
    """La v3 añade los grupos de clips (`group`, opcional): un documento v2 ya es válido en v3. Como en la v2, subir la
    versión impide que el editor 0.13 abra un proyecto con grupos y los pierda o lo rechace a medias."""
    return doc


def _v3_to_v4(doc: dict) -> dict:
    """La v4 añade las secuencias anidadas (`sequences` y el campo `sequence` de los clips compuestos), todo opcional: un
    documento v3 ya es válido en v4. Subir la versión impide que un editor anterior abra un proyecto con clips compuestos
    (sin medio) y falle al exportarlo o los pierda al guardar."""
    return doc


# from_version -> función(doc) -> doc de la versión siguiente
MIGRATIONS: dict[int, Callable[[dict], dict]] = {1: _v1_to_v2, 2: _v2_to_v3, 3: _v3_to_v4}


def migrate(doc: dict) -> tuple[dict, bool]:
    version = doc.get("schema_version")
    if not isinstance(version, int):
        raise VeditError("project.invalid", "El proyecto no indica su versión de formato.")
    if version > CURRENT_VERSION:
        raise VeditError(
            "project.too_new",
            "Este proyecto se creó con una versión más reciente del editor. Actualiza la aplicación para abrirlo.",
            f"versión {version} > {CURRENT_VERSION}",
        )
    changed = False
    while version < CURRENT_VERSION:
        step = MIGRATIONS.get(version)
        if step is None:
            raise VeditError("project.no_migration", f"No hay migración desde la versión {version}.")
        doc = step(doc)
        version += 1
        doc["schema_version"] = version
        changed = True
    return doc, changed
