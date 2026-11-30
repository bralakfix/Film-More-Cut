"""Varias ediciones como UNA operación deshacible.

Aplicar un lote de propuestas de comentarios (o un perfil con varios ajustes) debe poder revertirse de una vez: los pasos se
calculan en orden, cada uno sobre el resultado del anterior, y sus parches se concatenan en un solo parche.
"""

from __future__ import annotations

from collections.abc import Callable

from vedit_core.jsonpatch import apply_patch

from .ops import EditResult, apply_edit

Step = Callable[[dict], EditResult]


def edit_step(edit: dict) -> Step:
    """Paso que aplica una edición de la línea de tiempo (la misma que `apply_edit`)."""
    return lambda doc: apply_edit(doc, edit)


def apply_steps(doc: dict, steps: list[Step], label: str) -> tuple[EditResult, dict]:
    """Ejecuta los pasos en orden y devuelve (resultado con el parche conjunto, documento final).

    Si un paso falla, la excepción sube tal cual y no se cambia nada (los pasos no escriben, solo calculan)."""
    patch: list[dict] = []
    current = doc
    info: dict = {"steps": len(steps), "results": []}
    for step in steps:
        result = step(current)
        current, _ = apply_patch(current, result.patch)
        patch += result.patch
        info["results"].append({"label": result.label, **result.info})
    return EditResult(label, patch, info), current
