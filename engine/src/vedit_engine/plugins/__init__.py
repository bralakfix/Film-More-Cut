"""Plugins declarativos: manifiestos, plantillas de filtros, registro y catálogo (M13/M19)."""

from .catalog import PluginCatalog
from .registry import PluginRecord, check, discover

__all__ = ["PluginCatalog", "PluginRecord", "check", "discover"]
