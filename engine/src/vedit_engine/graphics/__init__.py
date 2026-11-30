"""Gráficos y escenas (M09): modelo, plantillas, exportación offscreen."""

from .export import SceneJob, frame_times, render_frames, resolve_assets
from .scene import empty_scene, is_static, validate_scene
from .template import check_scene_template, instantiate

__all__ = [
    "SceneJob",
    "check_scene_template",
    "empty_scene",
    "frame_times",
    "instantiate",
    "is_static",
    "render_frames",
    "resolve_assets",
    "validate_scene",
]
