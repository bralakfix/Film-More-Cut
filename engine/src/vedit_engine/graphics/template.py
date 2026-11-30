"""Plantillas de gráficos: un plugin `graphics_template` declara parámetros y una escena con huecos.

En la escena de la plantilla:
- `{"$param": "nombre"}` se sustituye por el valor del parámetro (o de las variables implícitas `aspect` y `duration`).
- `{"$add": [a, b…]}` y `{"$mul": [a, b…]}` suman o multiplican valores (números o `$param`).
- `{"$sec": 0.3}` es un instante a 0,3 s del inicio; `{"$end": -0.3}`, a 0,3 s ANTES del final del clip. Dentro
  pueden ir también `{"$param": …}`.
- En textos, `{nombre}` se sustituye por el parámetro de ese nombre; las llaves de otro tipo (como `{value}` de los
  contadores) se dejan tal cual.
"""

from __future__ import annotations

import copy
import math
import re

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from ..plugins import templates
from . import scene as scene_mod

F = tb.FLICKS_PER_SECOND
IMPLICIT = ("aspect", "duration")
_HOLE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


class _Missing(Exception):
    pass


def _walk_refs(value, found: set[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "$param" and isinstance(item, str):
                found.add(item)
            else:
                _walk_refs(item, found)
    elif isinstance(value, list):
        for item in value:
            _walk_refs(item, found)


def _substitute(value, values: dict, duration: int):
    if isinstance(value, dict):
        if len(value) == 1:
            ((key, inner),) = value.items()
            if key == "$param":
                if inner not in values:
                    raise _Missing(inner)
                return values[inner]
            if key == "$sec":
                return max(0, round(float(_substitute(inner, values, duration)) * F))
            if key == "$end":
                return max(0, duration + round(float(_substitute(inner, values, duration)) * F))
            if key in ("$add", "$mul") and isinstance(inner, list):
                nums = [float(_substitute(v, values, duration)) for v in inner]
                return sum(nums) if key == "$add" else math.prod(nums)
        return {k: _substitute(v, values, duration) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute(v, values, duration) for v in value]
    if isinstance(value, str):

        def fill(m: re.Match) -> str:
            name = m.group(1)
            if name not in values:
                return m.group(0)
            v = values[name]
            return format(v, ".10g") if isinstance(v, float) else str(v)

        return _HOLE.sub(fill, value)
    return value


def instantiate(
    template: dict, schema: dict | None, given: dict | None, *, aspect: float, duration: int, plugin_id: str
) -> dict:
    """Escena concreta a partir de la plantilla, los parámetros del usuario y el tamaño/duración del clip."""
    values = templates.resolve_params(plugin_id, schema, given)
    values = {**values, "aspect": aspect, "duration": duration / F}
    try:
        out = _substitute(copy.deepcopy(template), values, duration)
    except _Missing as exc:
        raise VeditError(
            "scene.bad_template", f"La plantilla usa un parámetro que no existe: {exc}", plugin_id
        ) from exc
    _normalize_keys(out["nodes"], duration)
    scene_mod.validate_scene(out)
    return out


def _normalize_keys(nodes: list, duration: int) -> None:
    """Deja los keyframes en orden, dentro de la duración del clip y sin instantes repetidos (un clip corto comprime las
    animaciones de entrada y salida: si dos puntos caen en el mismo instante, manda el último)."""
    for node, _ in scene_mod.walk(nodes):
        for prop, points in list((node.get("keys") or {}).items()):
            merged: dict[int, dict] = {}
            for p in sorted(points, key=lambda p: p["t"]):
                merged[min(p["t"], duration)] = {**p, "t": min(p["t"], duration)}
            node["keys"][prop] = [merged[t] for t in sorted(merged)]


def check_scene_template(data: object, manifest: dict) -> list[str]:
    """Errores de la escena de una plantilla (parámetros no declarados o una escena inválida con sus valores por defecto)."""
    schema = manifest.get("config_schema")
    if not isinstance(data, dict):
        return ["La escena de la plantilla debe ser un objeto."]
    declared = set((schema or {}).get("properties") or {}) | set(IMPLICIT)
    refs: set[str] = set()
    _walk_refs(data, refs)
    errors = [
        f"La escena usa el parámetro «{r}», que no está declarado en «config_schema»." for r in sorted(refs - declared)
    ]
    if "value" in declared:
        errors.append("«value» está reservado para los contadores: elige otro nombre de parámetro.")
    if errors:
        return errors
    try:
        instantiate(data, schema, None, aspect=16 / 9, duration=5 * F, plugin_id=manifest["id"])
    except VeditError as exc:
        return [f"Con sus valores por defecto la escena no es válida: {exc.user_message}"]
    return []
