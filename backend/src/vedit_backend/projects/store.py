"""Archivo de proyecto .vedit (SQLite, ADR-06).

- `document`: el JSON canónico actual (validado contra project.schema.json).
- `operations`: registro de cada cambio con su parche y su inversa (deshacer/rehacer, ADR-07).
- `snapshots`: copias completas periódicas del documento.

Cada operación se confirma en su propia transacción: lo confirmado sobrevive a un cierre brusco.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import unicodedata
import uuid
from datetime import UTC, datetime
from pathlib import Path

from vedit_core.errors import SchemaValidationError, VeditError
from vedit_core.jsonpatch import PatchError, apply_patch
from vedit_core.schemas import validate, validate_changes
from vedit_engine.timeline import apply_edit, validate_semantics

from .migrations import CURRENT_VERSION, migrate

FILE_FORMAT = 1
SNAPSHOT_EVERY = 50
BACKUPS_KEPT = 10

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS document (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL,
    json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS operations (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    author TEXT NOT NULL,
    type TEXT NOT NULL,
    label TEXT NOT NULL,
    patch TEXT NOT NULL,
    inverse TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('applied', 'undone', 'discarded'))
);
CREATE TABLE IF NOT EXISTS snapshots (version INTEGER PRIMARY KEY, ts TEXT NOT NULL, json TEXT NOT NULL);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def slugify(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return text[:60] or "proyecto"


def new_document(name: str) -> dict:
    return {
        "schema_version": CURRENT_VERSION,
        "id": uuid.uuid4().hex[:12],
        "name": name,
        "created_at": _now(),
        "settings": {"width": 1920, "height": 1080, "fps": {"num": 30, "den": 1}, "sample_rate": 48000},
        "media": [],
        "timeline": {"tracks": []},
        "captions": [],
        "comments": [],
    }


def with_settings(doc: dict, settings: dict) -> dict:
    """Ajustes iniciales de un proyecto nuevo (resolución y fps) con las mismas reglas que la operación «settings.update»
    del inspector, más dimensiones pares (las exigen los códecs de vídeo con submuestreo 4:2:0). Si se eligen, quedan
    fijados (`format_locked`): el primer vídeo que se añada no los cambia, aunque coincidan con los de por defecto."""
    wanted = {k: settings[k] for k in ("width", "height", "fps") if settings.get(k) is not None}
    if not wanted:
        return doc  # sin elección: el primer vídeo impone su formato, como siempre
    if any(isinstance(wanted.get(k), int) and wanted[k] % 2 for k in ("width", "height")):
        raise VeditError("project.bad_settings", "El ancho y el alto del proyecto deben ser números pares.")
    if any(doc["settings"].get(k) != v for k, v in wanted.items()):
        result = apply_edit(doc, {"op": "settings.update", **wanted})
        doc, _ = apply_patch(doc, result.patch)
    doc["settings"]["format_locked"] = True
    return doc


class Project:
    def __init__(self, path: Path, conn: sqlite3.Connection, doc: dict, version: int):
        self.path = path
        self._conn = conn
        self.document = doc
        self.version = version

    # ---- Crear / abrir ---------------------------------------------------------------------------
    @classmethod
    def create(cls, projects_dir: Path, name: str, settings: dict | None = None) -> Project:
        name = name.strip()
        if not name:
            raise VeditError("project.name_required", "El proyecto necesita un nombre.")
        doc = with_settings(new_document(name), settings or {})  # se valida antes de crear la carpeta
        slug = slugify(name)
        folder = projects_dir / slug
        n = 2
        while folder.exists():
            folder = projects_dir / f"{slug}-{n}"
            n += 1
        folder.mkdir(parents=True)
        path = folder / f"{folder.name}.vedit"
        validate("project", doc)
        conn = cls._connect(path)
        with conn:
            conn.executescript(_SCHEMA)
            conn.executemany(
                "INSERT INTO meta(key, value) VALUES(?, ?)", [("file_format", str(FILE_FORMAT)), ("created_at", _now())]
            )
            conn.execute("INSERT INTO document(id, version, json) VALUES(1, 0, ?)", (json.dumps(doc),))
            conn.execute("INSERT INTO snapshots(version, ts, json) VALUES(0, ?, ?)", (_now(), json.dumps(doc)))
        return cls(path, conn, doc, 0)

    @classmethod
    def open(cls, path: Path, backups_dir: Path | None = None) -> Project:
        path = Path(path)
        if not path.is_file():
            raise VeditError("project.not_found", f"No existe el proyecto: {path.name}", str(path))
        try:
            conn = cls._connect(path)
            check = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if check != "ok":
                raise VeditError(
                    "project.corrupt",
                    "El archivo del proyecto está dañado. Restaura una copia de seguridad desde la carpeta backups.",
                    check,
                )
            fmt = int(conn.execute("SELECT value FROM meta WHERE key='file_format'").fetchone()[0])
            version, raw = conn.execute("SELECT version, json FROM document WHERE id=1").fetchone()
        except sqlite3.DatabaseError as exc:
            raise VeditError(
                "project.corrupt", f"«{path.name}» no es un proyecto válido o está dañado.", str(exc)
            ) from exc
        if fmt > FILE_FORMAT:
            raise VeditError("project.too_new", "Este proyecto requiere una versión más reciente del editor.")
        if backups_dir is not None:
            backup(conn, path, backups_dir)

        original = json.loads(raw)
        old_version = original.get("schema_version")  # `migrate` cambia el documento en el sitio
        doc, migrated = migrate(original)
        try:
            validate("project", doc)
        except SchemaValidationError as exc:
            raise VeditError(
                "project.invalid", "El proyecto no cumple el formato esperado.", "; ".join(exc.errors[:5])
            ) from exc
        project = cls(path, conn, doc, version)
        if migrated:
            # Copia íntegra del archivo tal como estaba ANTES de migrarlo (fuera de la rotación de copias: no se borra).
            premigration_copy(conn, path, backups_dir, old_version)
            with conn:
                conn.execute("UPDATE document SET json=? WHERE id=1", (json.dumps(doc),))
        return project

    @staticmethod
    def _connect(path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(path, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def close(self) -> None:
        self._conn.close()

    def backup(self, backups_dir: Path, subfolder: str | None = None, kept: int = BACKUPS_KEPT) -> Path:
        """Copia de seguridad del estado confirmado (ver la función `backup`)."""
        return backup(self._conn, self.path, backups_dir, subfolder, kept)

    # ---- Operaciones -----------------------------------------------------------------------------
    def apply(self, type_: str, label: str, patch: list[dict], author: str = "user") -> dict:
        """Aplica un cambio validado y lo registra. Descarta el historial de rehacer."""
        new_doc, inverse = self._patched(patch)
        with self._conn:
            self._conn.execute("UPDATE operations SET state='discarded' WHERE state='undone'")
            cur = self._conn.execute(
                "INSERT INTO operations(ts, author, type, label, patch, inverse, state) VALUES(?,?,?,?,?,?,'applied')",
                (_now(), author, type_, label, json.dumps(patch), json.dumps(inverse)),
            )
            self._store(new_doc)
        return {"seq": cur.lastrowid, "type": type_, "label": label, "author": author}

    def undo(self) -> dict | None:
        row = self._conn.execute(
            "SELECT seq, label, inverse FROM operations WHERE state='applied' ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        new_doc, _ = self._patched(json.loads(row[2]))
        with self._conn:
            self._conn.execute("UPDATE operations SET state='undone' WHERE seq=?", (row[0],))
            self._store(new_doc)
        return {"seq": row[0], "label": row[1]}

    def redo(self) -> dict | None:
        row = self._conn.execute(
            "SELECT seq, label, patch FROM operations WHERE state='undone' ORDER BY seq ASC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        new_doc, _ = self._patched(json.loads(row[2]))
        with self._conn:
            self._conn.execute("UPDATE operations SET state='applied' WHERE seq=?", (row[0],))
            self._store(new_doc)
        return {"seq": row[0], "label": row[1]}

    def history(self, limit: int = 100) -> list[dict]:
        rows = self._conn.execute(
            "SELECT seq, ts, author, type, label, state FROM operations WHERE state != 'discarded' "
            "ORDER BY seq DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(zip(("seq", "ts", "author", "type", "label", "state"), r, strict=True)) for r in rows]

    def last_operation_seq(self) -> int | None:
        row = self._conn.execute("SELECT MAX(seq) FROM operations").fetchone()
        return row[0] if row else None

    def latest_applied_seq(self) -> int | None:
        row = self._conn.execute("SELECT MAX(seq) FROM operations WHERE state='applied'").fetchone()
        return row[0] if row else None

    def operation_state(self, seq: int) -> str | None:
        """Estado de una operación del historial: applied, undone, discarded (o None si no existe)."""
        row = self._conn.execute("SELECT state FROM operations WHERE seq=?", (seq,)).fetchone()
        return row[0] if row else None

    def can_undo_redo(self) -> tuple[bool, bool]:
        states = {r[0] for r in self._conn.execute("SELECT DISTINCT state FROM operations").fetchall()}
        return "applied" in states, "undone" in states

    def _patched(self, patch: list[dict]) -> tuple[dict, list[dict]]:
        try:
            new_doc, inverse = apply_patch(self.document, patch)
        except PatchError as exc:
            raise VeditError(
                "project.bad_operation", "La operación no se puede aplicar al proyecto.", str(exc)
            ) from exc
        try:
            # Solo lo que cambió: el documento actual ya es válido (se valida entero al crearlo y al abrirlo). Validar
            # todo costaba 7,6 s por edición con un proyecto de 2 h 44 min de subtítulos.
            validate_changes("project", self.document, new_doc)
        except SchemaValidationError as exc:
            raise VeditError(
                "project.bad_operation",
                "La operación dejaría el proyecto en un estado inválido.",
                "; ".join(exc.errors[:5]),
            ) from exc
        validate_semantics(new_doc)  # solapes, medios inexistentes, rangos y parámetros (TimelineError)
        return new_doc, inverse

    def _store(self, doc: dict) -> None:
        self.version += 1
        self._conn.execute("UPDATE document SET version=?, json=? WHERE id=1", (self.version, json.dumps(doc)))
        if self.version % SNAPSHOT_EVERY == 0:
            self._conn.execute(
                "INSERT OR REPLACE INTO snapshots(version, ts, json) VALUES(?,?,?)",
                (self.version, _now(), json.dumps(doc)),
            )
        self.document = doc


def backup(
    conn: sqlite3.Connection, path: Path, backups_dir: Path, subfolder: str | None = None, kept: int = BACKUPS_KEPT
) -> Path:
    """Copia consistente (API de backup de SQLite) y rotación: se guardan las últimas `kept` de esa carpeta.
    Con `subfolder` (p. ej. las copias automáticas) la rotación es aparte y no desplaza las copias al abrir."""
    folder = backups_dir / path.stem / subfolder if subfolder else backups_dir / path.stem
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    dest = folder / f"{stamp}.vedit"
    n = 1
    while dest.exists():  # el reloj de Windows avanza a saltos de ~15 ms: dos copias seguidas pueden coincidir
        dest = folder / f"{stamp}_{n}.vedit"  # «_» ordena detrás de «.»: la rotación sigue viéndola como la más nueva
        n += 1
    target = sqlite3.connect(dest)
    try:
        conn.backup(target)
    finally:
        target.close()
    for old in sorted(folder.glob("*.vedit"))[:-kept]:
        old.unlink()
    return dest


def premigration_copy(conn: sqlite3.Connection, path: Path, backups_dir: Path | None, old_version: object) -> Path:
    """Guarda el proyecto sin migrar en `backups/<proyecto>/migraciones/` (o junto al archivo si no hay carpeta de
    copias). Esa subcarpeta no entra en la rotación de `backup`: la copia se conserva hasta que el usuario la borre."""
    folder = (backups_dir / path.stem / "migraciones") if backups_dir is not None else path.parent
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = folder / f"{path.stem}.antes-de-migrar-v{old_version}.{stamp}.vedit"
    target = sqlite3.connect(dest)
    try:
        conn.backup(target)
    finally:
        target.close()
    return dest


def restore_backup(backup_path: Path, project_path: Path) -> None:
    shutil.copy2(backup_path, project_path)
