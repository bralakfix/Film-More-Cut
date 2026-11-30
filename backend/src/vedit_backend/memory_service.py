"""Servicio de memoria de estilo (Fase 7): reglas por ámbito, correcciones y propuestas de reglas aprendidas.

Las reglas son archivos Markdown (`memory/`) que el usuario puede abrir y editar. Aprender NUNCA activa nada: las correcciones
repetidas generan reglas «propuestas» y solo el usuario las pasa a «activas».
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_ai.memory import (
    SCOPE_LABEL,
    SETTINGS,
    MemoryStore,
    Rule,
    consume_once,
    new_id,
    propose,
    resolve,
)
from vedit_core.errors import VeditError

if TYPE_CHECKING:
    from .workspace import Workspace

EXPERIMENTS_KEY = "memory.experiments"


class MemoryService:
    def __init__(self, ws: Workspace, root: Path):
        self.ws = ws
        self.store = MemoryStore(root)
        self.root = root

    def close(self) -> None:
        self.store.close()

    # ---- Experimentos ----------------------------------------------------------------------------
    def experiments_enabled(self) -> bool:
        row = self.ws._index.execute("SELECT value FROM settings WHERE key=?", (EXPERIMENTS_KEY,)).fetchone()
        return bool(row and row[0] == "1")

    def set_experiments(self, enabled: bool) -> dict:
        with self.ws._index:
            self.ws._index.execute(
                "INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (EXPERIMENTS_KEY, "1" if enabled else "0"),
            )
        return {"experiments": enabled}

    # ---- Contexto del proyecto abierto -----------------------------------------------------------
    def context(self) -> dict:
        """Proyecto, canal y perfil del proyecto abierto ({} si no hay ninguno)."""
        with self.ws.lock:
            if not self.ws.project:
                return {}
            doc = self.ws.project.document
            return {
                "project_id": doc["id"],
                "channel": doc["settings"].get("channel"),
                "profile": doc["settings"].get("editing_profile"),
            }

    def effective(self) -> dict:
        """Ajustes que valen ahora (con de dónde sale cada uno) para el proyecto abierto; sin proyecto, solo lo global."""
        ctx = self.context()
        eff = resolve(
            self.store, project_id=ctx.get("project_id"), channel=ctx.get("channel"), profile=ctx.get("profile"),
            experiments=self.experiments_enabled(),
        )  # fmt: skip
        return {**eff.to_dict(), "channel": ctx.get("channel"), "project_id": ctx.get("project_id")}

    def value(self, key: str, default: object = None) -> object:
        ctx = self.context()
        eff = resolve(
            self.store, project_id=ctx.get("project_id"), channel=ctx.get("channel"), profile=ctx.get("profile"),
            experiments=self.experiments_enabled(),
        )  # fmt: skip
        return eff.value(key, default)

    def defaults(self) -> dict:
        """Valores habituales del usuario para el proyecto abierto: {clave: valor} (los que la UI y los servicios usan de partida)."""
        return {k: v["value"] for k, v in self.effective()["settings"].items()}

    def consume_once(self, rule_ids: list[str]) -> None:
        consume_once(self.store, rule_ids)

    # ---- Reglas ----------------------------------------------------------------------------------
    @staticmethod
    def _view(rule: Rule) -> dict:
        return {
            **rule.to_dict(),
            "scope_label": SCOPE_LABEL[rule.scope],
            "label": SETTINGS[rule.key].label if rule.key else None,
        }

    def listing(self, scope: str | None = None, status: str | None = None) -> dict:
        rules = self.store.list(scope=scope, status=status)
        return {
            "rules": [self._view(r) for r in rules],
            "problems": self.store.problems,
            "folder": str(self.root),
            "experiments": self.experiments_enabled(),
            "settings": {k: {"label": s.label, "type": s.type, "lo": s.lo, "hi": s.hi, "choices": list(s.choices)} for k, s in SETTINGS.items()},
            "scopes": SCOPE_LABEL,
        }  # fmt: skip

    def get(self, rule_id: str) -> dict:
        rule = self.store.get(rule_id)
        return {
            **self._view(rule),
            "path": str(self.store.path_of(rule_id)),
            "markdown": self.store.path_of(rule_id).read_text(encoding="utf-8"),
        }

    def create(self, data: dict) -> dict:
        """Regla escrita por el usuario: queda activa (la pidió él)."""
        scope = data.get("scope", "global")
        scope_key = data.get("scope_key")
        if scope in ("project",) and not scope_key:
            scope_key = self.context().get("project_id")
        if scope == "channel" and not scope_key:
            scope_key = self.context().get("channel")
        rule = Rule(
            id=new_id(), scope=scope, scope_key=scope_key, status=data.get("status", "active"), kind=data.get("kind", "instruction"),
            title=(data.get("title") or "").strip(), text=(data.get("text") or "").strip(), key=data.get("key"), value=data.get("value"),
            source="user",
        )  # fmt: skip
        if rule.kind == "setting" and not rule.title:
            rule.title = SETTINGS[rule.key].label if rule.key in SETTINGS else "Ajuste"
        if rule.kind == "instruction" and not rule.title:
            rule.title = rule.text[:60]
        if rule.status == "active":
            rule.approved = datetime.now(UTC).isoformat()
        return self._view(self.store.save(rule))

    def update(self, rule_id: str, changes: dict) -> dict:
        rule = self.store.get(rule_id)
        for field in ("title", "text", "value", "scope", "scope_key", "key"):
            if field in changes:
                setattr(rule, field, changes[field])
        if "status" in changes and changes["status"] != rule.status:
            return self.set_status(rule_id, changes["status"], rule=rule)
        return self._view(self.store.save(rule))

    def set_status(
        self,
        rule_id: str,
        status: str,
        *,
        scope: str | None = None,
        scope_key: str | None = None,
        rule: Rule | None = None,
    ) -> dict:
        """Activar, desactivar o rechazar. Activar una regla propuesta es la ÚNICA forma de que empiece a valer."""
        rule = rule or self.store.get(rule_id)
        if scope is not None:
            rule.scope, rule.scope_key = scope, scope_key
            if scope == "project" and not scope_key:
                rule.scope_key = self.context().get("project_id")
            if scope == "channel" and not scope_key:
                rule.scope_key = self.context().get("channel")
        rule.status = status
        if status == "active":
            rule.approved = datetime.now(UTC).isoformat()
        return self._view(self.store.save(rule))

    def delete(self, rule_id: str) -> None:
        self.store.delete(rule_id)

    # ---- Correcciones y aprendizaje --------------------------------------------------------------
    def record(self, kind: str, key: str, value: object = None, context: dict | None = None) -> list[dict]:
        """Anota una corrección del usuario y devuelve las reglas nuevas PROPUESTAS que eso justifique (si alguna)."""
        ctx = self.context()
        self.store.record(
            kind, key, value, project_id=ctx.get("project_id"), channel=ctx.get("channel"), context=context
        )
        created = propose(self.store)
        if created:
            self.ws.events.publish({"type": "memory", "proposed": [r.id for r in created]})
        return [self._view(r) for r in created]

    def note_choice(self, key: str, value: object, fallback: object = None) -> list[dict]:
        """El usuario eligió `value` para un ajuste: si difiere de lo que valía (memoria/perfil, o `fallback`), es una corrección."""
        spec = SETTINGS.get(key)
        if spec is None or value is None:
            return []
        current = self.value(key)
        if current is None:
            current = fallback
        if current is None:
            return []
        if spec.type == "number":
            if abs(float(current) - float(value)) <= spec.tolerance / 2:
                return []
        elif current == value:
            return []
        return self.record(f"set:{key}", "value", value, {"was": current})

    def corrections(self, kind: str | None = None) -> list[dict]:
        return self.store.corrections(kind=kind)

    def propose_now(self) -> list[dict]:
        return [self._view(r) for r in propose(self.store)]

    def clear_corrections(self) -> None:
        self.store.clear_corrections()

    def check_setting(self, key: str) -> None:
        if key not in SETTINGS:
            raise VeditError("memory.bad_rule", f"Ajuste desconocido: «{key}».")
