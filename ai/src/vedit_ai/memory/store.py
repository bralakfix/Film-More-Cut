"""Almacén de la memoria de estilo: archivos Markdown (fuente de verdad) + índice SQLite + registro de correcciones.

Estructura en `memory/`:
    global/<id>.md                 reglas para todo
    channels/<canal>/<id>.md       reglas de un canal o tipo de video
    projects/<id-proyecto>/<id>.md reglas de un proyecto
    once/<id>.md                   reglas «solo esta vez» (se gastan al usarse)
    experimental/<id>.md           reglas a prueba (solo se usan si activas los experimentos)

El índice (`.index.db`) se reconstruye solo cuando cambia un archivo (tamaño o fecha), así que editar los `.md` a mano
funciona y las preferencias persisten al reiniciar. Un archivo ilegible no tumba al resto: se lista como «problema».
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from vedit_core.errors import VeditError

from .rules import Rule, from_markdown, to_markdown, validate_rule

_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def safe_name(text: str) -> str:
    return _SAFE.sub("-", text.strip()).strip("-.") or "x"


class MemoryStore:
    def __init__(self, root: Path, index_path: Path | None = None):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.problems: list[dict] = []
        self._db = sqlite3.connect(index_path or (root / ".index.db"), check_same_thread=False)
        with self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS rules (id TEXT PRIMARY KEY, path TEXT NOT NULL, mtime_ns INTEGER, size INTEGER, "
                "scope TEXT, scope_key TEXT, status TEXT, kind TEXT, key TEXT, json TEXT)"
            )
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS corrections (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, project_id TEXT, "
                "channel TEXT, kind TEXT, key TEXT, value TEXT, context TEXT, rule_id TEXT)"
            )

    def close(self) -> None:
        self._db.close()

    # ---- Rutas -----------------------------------------------------------------------------------
    def folder_for(self, scope: str, scope_key: str | None) -> Path:
        if scope == "global":
            return self.root / "global"
        if scope == "channel":
            return self.root / "channels" / safe_name(scope_key or "")
        if scope == "project":
            return self.root / "projects" / safe_name(scope_key or "")
        return self.root / scope  # once, experimental

    def path_for(self, rule: Rule) -> Path:
        return self.folder_for(rule.scope, rule.scope_key) / f"{rule.id}.md"

    # ---- Sincronización con los archivos ---------------------------------------------------------
    def sync(self) -> None:
        """Pone el índice al día con los archivos (altas, cambios a mano y borrados)."""
        with self.lock:
            known = {r[0]: r for r in self._db.execute("SELECT id, path, mtime_ns, size FROM rules")}
            seen: set[str] = set()
            self.problems = []
            for path in sorted(self.root.rglob("r-*.md")):
                try:
                    st = path.stat()
                except OSError:
                    continue
                rid = path.stem
                prev = known.get(rid)
                if rid in seen:
                    self.problems.append({"path": str(path), "reason": f"Id repetido: {rid} aparece en otro archivo."})
                    continue
                if prev and prev[1] == str(path) and prev[2] == st.st_mtime_ns and prev[3] == st.st_size:
                    seen.add(rid)
                    continue
                try:
                    rule = from_markdown(path.read_text(encoding="utf-8"))
                    if rule.id != rid:
                        raise VeditError("memory.bad_file", f"El nombre del archivo debe ser {rule.id}.md.")
                except (VeditError, OSError, UnicodeDecodeError) as exc:
                    self.problems.append({"path": str(path), "reason": getattr(exc, "user_message", str(exc))})
                    if prev:
                        with self._db:
                            self._db.execute("DELETE FROM rules WHERE id=?", (rid,))
                    continue
                self._index(rule, path, st.st_mtime_ns, st.st_size)
                seen.add(rid)
            for rid in set(known) - seen:
                with self._db:
                    self._db.execute("DELETE FROM rules WHERE id=?", (rid,))

    def _index(self, rule: Rule, path: Path, mtime_ns: int, size: int) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO rules(id, path, mtime_ns, size, scope, scope_key, status, kind, key, json) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (rule.id, str(path), mtime_ns, size, rule.scope, rule.scope_key, rule.status, rule.kind, rule.key,
                 json.dumps(rule.to_dict(), ensure_ascii=False)),
            )  # fmt: skip

    # ---- Reglas ----------------------------------------------------------------------------------
    def list(self, scope: str | None = None, status: str | None = None, scope_key: str | None = None) -> list[Rule]:
        with self.lock:
            self.sync()
            sql, args = "SELECT json FROM rules WHERE 1=1", []
            for col, val in (("scope", scope), ("status", status), ("scope_key", scope_key)):
                if val is not None:
                    sql += f" AND {col}=?"
                    args.append(val)
            rows = self._db.execute(sql + " ORDER BY json_extract(json, '$.updated') DESC", args).fetchall()
            return [Rule(**json.loads(r[0])) for r in rows]

    def get(self, rule_id: str) -> Rule:
        with self.lock:
            self.sync()
            row = self._db.execute("SELECT json FROM rules WHERE id=?", (rule_id,)).fetchone()
            if not row:
                raise VeditError("memory.unknown", "Esa regla no existe.", rule_id)
            return Rule(**json.loads(row[0]))

    def path_of(self, rule_id: str) -> Path:
        with self.lock:
            self.sync()
            row = self._db.execute("SELECT path FROM rules WHERE id=?", (rule_id,)).fetchone()
            if not row:
                raise VeditError("memory.unknown", "Esa regla no existe.", rule_id)
            return Path(row[0])

    def save(self, rule: Rule) -> Rule:
        """Escribe la regla en su archivo (y la quita de otro si cambió de ámbito)."""
        with self.lock:
            validate_rule(rule)
            rule.updated = _now()
            target = self.path_for(rule)
            old = self._db.execute("SELECT path FROM rules WHERE id=?", (rule.id,)).fetchone()
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            tmp.write_text(to_markdown(rule), encoding="utf-8")
            tmp.replace(target)
            if old and Path(old[0]) != target:
                Path(old[0]).unlink(missing_ok=True)
            st = target.stat()
            self._index(rule, target, st.st_mtime_ns, st.st_size)
            return rule

    def delete(self, rule_id: str) -> None:
        with self.lock:
            path = self.path_of(rule_id)
            path.unlink(missing_ok=True)
            with self._db:
                self._db.execute("DELETE FROM rules WHERE id=?", (rule_id,))

    def set_status(self, rule_id: str, status: str) -> Rule:
        rule = self.get(rule_id)
        rule.status = status
        if status == "active" and not rule.approved:
            rule.approved = _now()
        return self.save(rule)

    # ---- Correcciones ----------------------------------------------------------------------------
    def record(
        self, kind: str, key: str, value: object = None, *, project_id: str | None = None,
        channel: str | None = None, context: dict | None = None,
    ) -> int:  # fmt: skip
        """Anota una corrección del usuario (algo que cambió respecto a lo propuesto o por defecto)."""
        with self.lock, self._db:
            cur = self._db.execute(
                "INSERT INTO corrections(ts, project_id, channel, kind, key, value, context, rule_id) VALUES(?,?,?,?,?,?,?,NULL)",
                (_now(), project_id, channel, kind, key, json.dumps(value, ensure_ascii=False),
                 json.dumps(context or {}, ensure_ascii=False)),
            )  # fmt: skip
            return int(cur.lastrowid or 0)

    def corrections(self, *, unlinked_only: bool = False, kind: str | None = None) -> list[dict]:
        with self.lock:
            sql, args = (
                "SELECT id, ts, project_id, channel, kind, key, value, context, rule_id FROM corrections WHERE 1=1",
                [],
            )
            if unlinked_only:
                sql += " AND rule_id IS NULL"
            if kind:
                sql += " AND kind=?"
                args.append(kind)
            rows = self._db.execute(sql + " ORDER BY id", args).fetchall()
        names = ("id", "ts", "project_id", "channel", "kind", "key", "value", "context", "rule_id")
        out = []
        for r in rows:
            d = dict(zip(names, r, strict=True))
            d["value"], d["context"] = json.loads(d["value"]), json.loads(d["context"])
            out.append(d)
        return out

    def link_corrections(self, ids: list[int], rule_id: str) -> None:
        with self.lock, self._db:
            self._db.executemany("UPDATE corrections SET rule_id=? WHERE id=?", [(rule_id, i) for i in ids])

    def clear_corrections(self) -> None:
        with self.lock, self._db:
            self._db.execute("DELETE FROM corrections")
