"""Feedback por marca de tiempo (M14): de un comentario a una propuesta concreta, con confirmación cuando hace falta."""

from . import llm, rules
from .intents import INTENTS, Interpretation
from .planner import Planner, Unmappable, build_proposal

__all__ = ["INTENTS", "Interpretation", "Planner", "Unmappable", "build_proposal", "llm", "rules"]
