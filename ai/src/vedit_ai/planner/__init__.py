"""Planificador (M07): convierte los hallazgos del análisis en un EditPlan validado. La IA solo propone."""

from .build import CATEGORY_LABEL, build_operations, build_plan, summarize
from .pipeline import analyze
from .validate import ensure_valid, plan_problems

__all__ = ["CATEGORY_LABEL", "analyze", "build_operations", "build_plan", "ensure_valid", "plan_problems", "summarize"]
