"""Catálogo de plugins cargados: lo que el motor de render y de escenas consulta para usar un efecto, una transición o
una plantilla. Solo se pueden usar plugins con estado «loaded»; un plugin rechazado (permisos, filtros no permitidos,
manifiesto roto…) falla con su motivo en vez de usarse a medias."""

from __future__ import annotations

from pathlib import Path

from vedit_core.errors import VeditError
from vedit_core.paths import get_paths

from . import templates
from .registry import PluginRecord, discover

_cache: dict[str, tuple[tuple, PluginCatalog]] = {}


def _signature(plugins_dir: Path) -> tuple:
    files = sorted(plugins_dir.glob("*/*/plugin.json"))
    return tuple((str(f), f.stat().st_mtime_ns) for f in files)


class PluginCatalog:
    def __init__(self, records: list[PluginRecord]):
        self._records = {r.id: r for r in records}

    @classmethod
    def load(cls, plugins_dir: Path | None = None) -> PluginCatalog:
        """Catálogo de la carpeta de plugins (se vuelve a leer solo si cambió algún manifiesto)."""
        base = Path(plugins_dir or get_paths().plugins)
        sig = _signature(base) if base.is_dir() else ()
        hit = _cache.get(str(base))
        if hit and hit[0] == sig:
            return hit[1]
        catalog = cls(discover(base))
        _cache[str(base)] = (sig, catalog)
        return catalog

    def records(self, plugin_type: str | None = None) -> list[PluginRecord]:
        return [r for r in self._records.values() if plugin_type is None or r.type == plugin_type]

    def get(self, plugin_id: str, plugin_type: str) -> PluginRecord:
        rec = self._records.get(plugin_id)
        if rec is None:
            raise VeditError("plugins.unknown", f"El plugin «{plugin_id}» no está instalado.", plugin_id)
        if rec.status != "loaded":
            why = " ".join(rec.errors) or rec.status
            raise VeditError("plugins.unavailable", f"El plugin «{plugin_id}» no se puede usar: {why}", plugin_id)
        if rec.type != plugin_type:
            raise VeditError("plugins.wrong_type", f"«{plugin_id}» es de tipo {rec.type}, no {plugin_type}.", plugin_id)
        return rec

    def resolve(self, plugin_id: str, plugin_type: str, given: dict | None) -> tuple[PluginRecord, dict]:
        rec = self.get(plugin_id, plugin_type)
        return rec, templates.resolve_params(plugin_id, rec.config_schema, given)

    def effect_filter(self, plugin_id: str, given: dict | None) -> tuple[str, bool]:
        """Cadena de filtros del efecto con sus parámetros, y si su salida lleva transparencia (canal alfa)."""
        rec, values = self.resolve(plugin_id, "effect", given)
        chain = templates.render_template(rec.entry["ffmpeg_filter"], rec.config_schema, values)
        return chain, bool(rec.entry.get("alpha"))

    def transition_filter(self, plugin_id: str, given: dict | None, duration_s: str) -> str:
        """Filtro `xfade` de la transición para una duración dada (el núcleo pone `duration` y `offset`)."""
        rec, values = self.resolve(plugin_id, "transition", given)
        template = rec.entry["ffmpeg_filter"]
        if "{offset}" not in template and "offset=" not in template:
            template += ":offset=0"
        return templates.render_template(template, rec.config_schema, values, {"duration": duration_s, "offset": "0"})
