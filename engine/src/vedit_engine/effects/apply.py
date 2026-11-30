"""Efectos de un clip: lista ordenada de plugins `effect` con sus parámetros (`clip.params.effects`).

Cada elemento es `{"plugin": "builtin.effect.blur", "params": {...}, "enabled": true}`. Aquí solo se comprueba su
estructura y que el plugin exista y sus parámetros sean válidos; el filtro de FFmpeg lo construye el catálogo.
"""

from __future__ import annotations

from vedit_core.errors import VeditError

from ..plugins import PluginCatalog

MAX_EFFECTS = 8


def check_structure(effects: object) -> None:
    """Forma de la lista (sin consultar los plugins): sirve para la validación semántica del documento."""
    if not isinstance(effects, list) or len(effects) > MAX_EFFECTS:
        raise VeditError("timeline.bad_param", f"Los efectos deben ser una lista de hasta {MAX_EFFECTS}.")
    for item in effects:
        if (
            not isinstance(item, dict)
            or set(item) - {"plugin", "params", "enabled"}
            or not isinstance(item.get("plugin"), str)
        ):
            raise VeditError("timeline.bad_param", "Cada efecto debe ser {plugin, params, enabled}.")
        if "params" in item and not isinstance(item["params"], dict):
            raise VeditError("timeline.bad_param", "Los parámetros de un efecto deben ser un objeto.")
        if "enabled" in item and not isinstance(item["enabled"], bool):
            raise VeditError("timeline.bad_param", "«enabled» de un efecto debe ser sí o no.")


def check_plugins(effects: list[dict], catalog: PluginCatalog | None = None) -> None:
    """Que cada plugin esté instalado y cargado, y que sus parámetros sean válidos."""
    catalog = catalog or PluginCatalog.load()
    for item in effects:
        catalog.resolve(item["plugin"], "effect", item.get("params"))


def filters(effects: list[dict], catalog: PluginCatalog) -> tuple[list[str], bool]:
    """Filtros de FFmpeg de los efectos activos (en orden) y si alguno deja transparencia."""
    chains: list[str] = []
    alpha = False
    for item in effects:
        if item.get("enabled", True) is False:
            continue
        chain, has_alpha = catalog.effect_filter(item["plugin"], item.get("params"))
        chains.append(chain)
        alpha = alpha or has_alpha
    return chains, alpha
