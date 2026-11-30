"""Memoria de estilo y aprendizaje (M15): reglas por ámbito en archivos Markdown, índice SQLite, propuestas a partir de
correcciones repetidas y selección de los ajustes efectivos de un proyecto."""

from .proposer import MIN_COUNT, propose
from .resolver import Effective, consume_once, resolve
from .rules import SCOPE_LABEL, SCOPES, SETTINGS, STATUSES, Rule, from_markdown, new_id, to_markdown, validate_rule
from .store import MemoryStore

__all__ = [
    "MIN_COUNT",
    "SCOPES",
    "SCOPE_LABEL",
    "SETTINGS",
    "STATUSES",
    "Effective",
    "MemoryStore",
    "Rule",
    "consume_once",
    "from_markdown",
    "new_id",
    "propose",
    "resolve",
    "to_markdown",
    "validate_rule",
]
