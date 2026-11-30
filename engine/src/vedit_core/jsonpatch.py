"""Subconjunto de JSON Patch (RFC 6902: add, remove, replace) que además calcula la inversa.

Todas las modificaciones del proyecto se expresan como parches. La inversa permite
deshacer cualquier operación, sea del usuario, de la IA o de un comentario.
"""

from __future__ import annotations

import copy
from typing import Any


class PatchError(ValueError):
    pass


def _tokens(pointer: str) -> list[str]:
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise PatchError(f"Puntero inválido: {pointer!r}")
    return [t.replace("~1", "/").replace("~0", "~") for t in pointer[1:].split("/")]


def _escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _parent(doc: Any, tokens: list[str]) -> tuple[Any, str]:
    node = doc
    for t in tokens[:-1]:
        node = node[int(t)] if isinstance(node, list) else node[t]
    return node, tokens[-1]


def _index(container: list, token: str, allow_end: bool) -> int:
    if token == "-" and allow_end:
        return len(container)
    if not token.isdigit():
        raise PatchError(f"Índice inválido: {token!r}")
    i = int(token)
    if i > len(container) or (i == len(container) and not allow_end):
        raise PatchError(f"Índice fuera de rango: {i}")
    return i


def _writable_parent(doc: Any, tokens: list[str], fresh: set[int]) -> tuple[Any, str]:
    """Como `_parent`, pero copiando (en superficie) cada contenedor del camino que aún sea del documento original: el
    original no se toca y lo que no cambia se comparte (copia al escribir)."""
    node = doc
    for t in tokens[:-1]:
        key = int(t) if isinstance(node, list) else t
        child = node[key]
        if id(child) not in fresh and isinstance(child, dict | list):
            child = dict(child) if isinstance(child, dict) else list(child)
            node[key] = child
            fresh.add(id(child))
        node = child
    return node, tokens[-1]


def apply_patch(doc: Any, patch: list[dict]) -> tuple[Any, list[dict]]:
    """Aplica el parche sin modificar `doc`. Devuelve (nuevo_documento, parche_inverso).

    Solo se copian los contenedores que cambian; el resto se comparte con `doc` (antes se copiaba el documento entero:
    ~0,9 s por edición con 1,7 MB de subtítulos). Nadie debe modificar en el sitio ninguno de los dos documentos."""
    doc = dict(doc) if isinstance(doc, dict) else list(doc)
    fresh = {id(doc)}
    inverse: list[dict] = []
    for op in patch:
        kind, path = op["op"], op["path"]
        tokens = _tokens(path)
        if not tokens:
            raise PatchError("No se puede modificar la raíz del documento")
        try:
            parent, last = _writable_parent(doc, tokens, fresh)
            if kind == "add":
                value = copy.deepcopy(op["value"])
                if isinstance(parent, list):
                    i = _index(parent, last, allow_end=True)
                    parent.insert(i, value)
                    real = "/".join([""] + [_escape(t) for t in tokens[:-1]] + [str(i)])
                    inverse.insert(0, {"op": "remove", "path": real})
                else:
                    if last in parent:
                        inverse.insert(0, {"op": "replace", "path": path, "value": copy.deepcopy(parent[last])})
                    else:
                        inverse.insert(0, {"op": "remove", "path": path})
                    parent[last] = value
            elif kind == "remove":
                if isinstance(parent, list):
                    i = _index(parent, last, allow_end=False)
                    old = parent.pop(i)
                else:
                    old = parent.pop(last)
                inverse.insert(0, {"op": "add", "path": path, "value": old})
            elif kind == "replace":
                if isinstance(parent, list):
                    i = _index(parent, last, allow_end=False)
                    old, parent[i] = parent[i], copy.deepcopy(op["value"])
                else:
                    if last not in parent:
                        raise PatchError(f"No existe {path}")
                    old, parent[last] = parent[last], copy.deepcopy(op["value"])
                inverse.insert(0, {"op": "replace", "path": path, "value": old})
            else:
                raise PatchError(f"Operación no soportada: {kind}")
        except (KeyError, IndexError, TypeError) as exc:
            raise PatchError(f"Ruta inválida {path}: {exc}") from exc
    return doc, inverse
