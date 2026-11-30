"""Carga y validación de los JSON Schema de schemas/ (fuente única de contratos, ADR-14)."""

from __future__ import annotations

import json
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from .errors import SchemaValidationError
from .paths import get_paths

BASE_URI = "https://vedit.local/schemas/"


@lru_cache(maxsize=1)
def _load() -> tuple[Registry, dict[str, dict]]:
    schemas: dict[str, dict] = {}
    for file in sorted(Path(get_paths().schemas).glob("*.schema.json")):
        schemas[file.name.removesuffix(".schema.json")] = json.loads(file.read_text(encoding="utf-8"))
    registry = Registry().with_resources(
        (BASE_URI + f"{name}.schema.json", Resource.from_contents(doc)) for name, doc in schemas.items()
    )
    return registry, schemas


def schema_names() -> list[str]:
    return sorted(_load()[1])


def get_schema(name: str) -> dict:
    return _load()[1][name]


@cache
def _validator(name: str) -> Draft202012Validator:
    registry, schemas = _load()
    return Draft202012Validator(schemas[name], registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER)


def validate(name: str, instance: Any) -> None:
    """Lanza SchemaValidationError con todos los errores encontrados."""
    errors = sorted(_validator(name).iter_errors(instance), key=lambda e: list(e.path))
    if errors:
        raise SchemaValidationError(name, [f"{'/'.join(map(str, e.path)) or '(raíz)'}: {e.message}" for e in errors])


def is_valid(name: str, instance: Any) -> bool:
    return _validator(name).is_valid(instance)


# ---- Validación incremental ---------------------------------------------------------------------------------------------
# Validar el documento entero en cada edición costaba 7,6 s con un proyecto de 2 h 44 min (1,7 MB de subtítulos): quitar
# una sección tardaba 10 s. Si el documento anterior era válido, basta con recorrer lo que cambió.

_MISSING = object()
# Palabras clave que solo miran el propio objeto o lista, no el contenido de sus propiedades o elementos.
_OBJECT_KEYS = {"type", "required", "additionalProperties", "properties", "description", "title", "minProperties",
                "maxProperties", "propertyNames", "const", "enum", "default", "examples", "$comment",
                "$schema", "$id", "$defs"}  # fmt: skip
_ARRAY_KEYS = {"type", "items", "description", "title", "minItems", "maxItems", "default", "examples", "$comment"}


def _resolve_local(root: dict, schema: Any) -> Any:
    """Sigue las `$ref` internas («#/$defs/x») sin más palabras clave. Lo demás se devuelve tal cual."""
    seen = 0
    while isinstance(schema, dict) and set(schema) <= {"$ref", "description"} and "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/$defs/") or seen > 20:
            return schema
        schema = root.get("$defs", {}).get(ref.removeprefix("#/$defs/"), schema)
        seen += 1
    return schema


def _changed_errors(v: Draft202012Validator, root: dict, schema: Any, old: Any, new: Any, path: tuple):
    if old is new:
        return
    if old is not _MISSING and type(old) is type(new) and old == new:
        return
    schema = _resolve_local(root, schema)
    if isinstance(schema, dict) and isinstance(new, dict) and isinstance(old, dict) and set(schema) <= _OBJECT_KEYS:
        props = schema.get("properties", {})
        shallow = {**schema, "properties": dict.fromkeys(props, True)}
        for e in v.descend(new, shallow):
            yield path + tuple(e.path), e.message
        extra = schema.get("additionalProperties", True)
        for key, value in new.items():
            sub = props.get(key, extra if isinstance(extra, dict) else None)
            if sub is not None:
                yield from _changed_errors(v, root, sub, old.get(key, _MISSING), value, (*path, key))
        return
    if isinstance(schema, dict) and isinstance(new, list) and isinstance(old, list) and set(schema) <= _ARRAY_KEYS:
        items = schema.get("items", True)
        for e in v.descend(new, {**schema, "items": True}):
            yield path + tuple(e.path), e.message
        by_id = {o["id"]: o for o in old if isinstance(o, dict) and isinstance(o.get("id"), str)}
        for i, item in enumerate(new):
            key = item.get("id") if isinstance(item, dict) else None
            prev = by_id.get(key, _MISSING) if isinstance(key, str) else _MISSING
            if prev is _MISSING and i < len(old):
                prev = old[i]
            yield from _changed_errors(v, root, items, prev, item, (*path, i))
        return
    # Caso general (combinaciones, referencias externas, valores simples): esta rama entera, como `validate`.
    for e in v.descend(new, schema):
        yield path + tuple(e.path), e.message


def validate_changes(name: str, old: Any, new: Any) -> None:
    """Como `validate(name, new)`, sabiendo que `old` era válido: solo se recorre lo que cambió (mismos errores)."""
    v = _validator(name)
    root = _load()[1][name]
    errors = sorted(_changed_errors(v, root, root, old, new, ()), key=lambda e: [str(p) for p in e[0]])
    if errors:
        raise SchemaValidationError(name, [f"{'/'.join(map(str, p)) or '(raíz)'}: {m}" for p, m in errors])
