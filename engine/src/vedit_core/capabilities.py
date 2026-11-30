"""Registro de capacidades (contrato 3.4.1).

Cada módulo registra proveedores que detectan, en el equipo real, qué funciones ofrece.
Un proveedor que falla no tumba el informe: se registra como capacidad con estado "error".
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Literal

Status = Literal["available", "degraded", "missing_dependency", "disabled", "planned", "error"]
Device = Literal["cpu", "gpu", "any"]

log = logging.getLogger(__name__)


@dataclass
class Capability:
    id: str
    module: str
    title: str
    status: Status
    provides: list[str] = field(default_factory=list)
    requires: list[str] = field(default_factory=list)
    device: Device = "any"
    version: str | None = None
    reason: str | None = None
    offline: bool = True
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


Provider = Callable[[], Iterable[Capability]]


class CapabilityRegistry:
    def __init__(self) -> None:
        self._providers: list[tuple[str, str, Provider]] = []

    def register(self, name: str, module: str, provider: Provider) -> None:
        self._providers.append((name, module, provider))

    def detect(self) -> list[Capability]:
        caps: list[Capability] = []
        for name, module, provider in self._providers:
            try:
                caps.extend(provider())
            except Exception as exc:
                log.exception("Proveedor de capacidades %s falló", name)
                caps.append(
                    Capability(
                        id=f"provider.{name}",
                        module=module,
                        title=f"Detección de {name}",
                        status="error",
                        reason=f"La detección falló: {exc}",
                    )
                )
        return _resolve_requirements(caps)

    def report(self) -> dict:
        return {
            "schema_version": 1,
            "generated_at": datetime.now(UTC).isoformat(),
            "capabilities": [c.to_dict() for c in self.detect()],
        }


def _resolve_requirements(caps: list[Capability]) -> list[Capability]:
    """Degrada a missing_dependency las capacidades cuyas dependencias no están disponibles."""
    by_id = {c.id: c for c in caps}
    changed = True
    while changed:
        changed = False
        for cap in caps:
            if cap.status not in ("available", "degraded"):
                continue
            missing = [
                r for r in cap.requires if by_id.get(r) is None or by_id[r].status not in ("available", "degraded")
            ]
            if missing:
                cap.status = "missing_dependency"
                cap.reason = "Falta: " + ", ".join(missing)
                changed = True
    return caps
