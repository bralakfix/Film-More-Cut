"""Registro de plugins (M19): la lógica vive en el motor (`vedit_engine.plugins`) para que el render y las escenas
usen exactamente las mismas reglas; el backend añade la aprobación y la ejecución aislada de plugins con código."""

from __future__ import annotations

from vedit_engine.plugins.registry import (
    CODE_ONLY_PERMISSIONS,
    NETWORK_TYPES,
    PluginRecord,
    PluginStatus,
    check,
    discover,
)

__all__ = ["CODE_ONLY_PERMISSIONS", "NETWORK_TYPES", "PluginRecord", "PluginStatus", "check", "discover"]
