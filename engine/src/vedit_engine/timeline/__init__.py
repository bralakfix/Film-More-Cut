"""Línea de tiempo (M02/M04): operaciones, validación y mapeo de tiempos."""

from .batch import apply_steps, edit_step
from .mapping import (
    clips_at,
    locate_source,
    removed_ranges,
    source_ranges_to_timeline,
    source_to_timeline,
    timeline_to_source,
)
from .model import Grid, TimelineError, clip_end, timeline_end
from .ops import EditResult, apply_edit
from .validate import validate_semantics

__all__ = [
    "EditResult",
    "Grid",
    "TimelineError",
    "apply_edit",
    "apply_steps",
    "clip_end",
    "clips_at",
    "edit_step",
    "locate_source",
    "removed_ranges",
    "source_ranges_to_timeline",
    "source_to_timeline",
    "timeline_end",
    "timeline_to_source",
    "validate_semantics",
]
