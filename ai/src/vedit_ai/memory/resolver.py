"""Selección de reglas por ámbito y ajustes efectivos de un proyecto.

Orden de prioridad (el primero que define un ajuste gana):
    «solo esta vez» > proyecto > perfil aplicado al proyecto > canal > experimental (si se activan) > global > nada
Los ajustes de tipo lista (muletillas que se conservan, gráficos que no se proponen) se UNEN entre ámbitos en vez de
sustituirse. Las instrucciones (texto libre para la IA) se acumulan, las más específicas primero.
"""

from __future__ import annotations

from dataclasses import dataclass

from .rules import SETTINGS, Rule
from .store import MemoryStore

# Ajustes que el perfil de edición del proyecto también define (clave de memoria → (sección, campo))
PROFILE_KEYS = {
    "analysis.preset": ("analysis", "preset"),
    "analysis.min_pause_s": ("analysis", "min_pause_s"),
    "analysis.keep_pause_s": ("analysis", "keep_pause_s"),
    "audio.duck_db": ("audio", "duck_db"),
    "audio.loudness_lufs": ("audio", "loudness_lufs"),
    "captions.preset": ("captions", "preset"),
    "feedback.confirm_destructive_over_s": ("feedback", "confirm_destructive_over_s"),
}
ORDER = ("once", "project", "profile", "channel", "experimental", "global")


@dataclass
class Effective:
    settings: dict[str, dict]  # clave → {value, source, rule_id|None, label}
    instructions: list[dict]  # [{text, scope, rule_id}]
    used_once: list[str]  # reglas «solo esta vez» que se aplicaron (se gastan al confirmar el uso)

    def value(self, key: str, default: object = None) -> object:
        item = self.settings.get(key)
        return item["value"] if item else default

    def to_dict(self) -> dict:
        return {"settings": self.settings, "instructions": self.instructions, "used_once": self.used_once}


def _applicable(rule: Rule, project_id: str | None, channel: str | None, experiments: bool) -> bool:
    if rule.status != "active":
        return False
    if rule.scope == "project":
        return rule.scope_key == project_id
    if rule.scope == "channel":
        return bool(channel) and rule.scope_key == channel
    if rule.scope == "experimental":
        return experiments
    if rule.scope == "once":
        return rule.scope_key in (None, project_id)
    return True


def resolve(
    store: MemoryStore, *, project_id: str | None = None, channel: str | None = None,
    profile: dict | None = None, experiments: bool = False,
) -> Effective:  # fmt: skip
    """Ajustes efectivos y reglas de texto para un proyecto (con su canal y su perfil aplicado)."""
    rules = [r for r in store.list() if _applicable(r, project_id, channel, experiments)]
    by_scope: dict[str, list[Rule]] = {s: [] for s in ORDER}
    for r in rules:
        by_scope[r.scope].append(r)
    # Los más recientes primero dentro de un ámbito.
    for lst in by_scope.values():
        lst.sort(key=lambda r: r.updated, reverse=True)

    settings: dict[str, dict] = {}
    for key, spec in SETTINGS.items():
        layers: list[tuple[str, object, str | None]] = []
        for scope in ORDER:
            if scope == "profile":
                if profile and key in PROFILE_KEYS:
                    section, field = PROFILE_KEYS[key]
                    value = (profile["profile"].get(section) or {}).get(field)
                    if value is not None:
                        layers.append(("profile", value, None))
                continue
            for r in by_scope[scope]:
                if r.kind == "setting" and r.key == key:
                    layers.append((scope, r.value, r.id))
        if not layers:
            continue
        if spec.type == "list":
            merged = sorted({v for _s, value, _r in layers for v in value})  # type: ignore[union-attr]
            sources = ", ".join(dict.fromkeys(s for s, _v, _r in layers))
            settings[key] = {"value": merged, "source": sources, "rule_id": None, "label": spec.label}
        else:
            scope, value, rid = layers[0]
            settings[key] = {"value": value, "source": scope, "rule_id": rid, "label": spec.label}

    instructions = [
        {"text": r.text, "scope": s, "rule_id": r.id}
        for s in ORDER
        for r in by_scope.get(s, [])
        if r.kind == "instruction"
    ]
    used_once = [r.id for r in by_scope["once"]]
    return Effective(settings, instructions, used_once)


def consume_once(store: MemoryStore, rule_ids: list[str]) -> None:
    """Gasta las reglas «solo esta vez» después de usarlas."""
    for rid in rule_ids:
        rule = store.get(rid)
        if rule.scope == "once" and rule.status == "active":
            store.set_status(rid, "used")
