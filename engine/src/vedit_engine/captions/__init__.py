"""Subtítulos (M06): modelo, segmentación, proyección sobre el montaje, estilos, formatos y validación."""

from .formats import iso_639_2, parse_ass, parse_srt, parse_vtt, to_ass, to_srt, to_vtt
from .model import SegmentRules
from .project import find_cue, project_cues
from .segment import build_set, group_words, make_segments
from .style import DEFAULT_STYLE, fit_style, font_px, list_fonts, load_presets, normalize_style, wrap_lines
from .validate import validate_cues

__all__ = [
    "DEFAULT_STYLE",
    "SegmentRules",
    "build_set",
    "find_cue",
    "fit_style",
    "font_px",
    "group_words",
    "iso_639_2",
    "list_fonts",
    "load_presets",
    "make_segments",
    "normalize_style",
    "parse_ass",
    "parse_srt",
    "parse_vtt",
    "project_cues",
    "to_ass",
    "to_srt",
    "to_vtt",
    "validate_cues",
    "wrap_lines",
]
