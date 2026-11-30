"""Conexión SQLite compartida entre hilos, con candado.

`database/app.db` (ajustes, proyectos recientes) se usa a la vez desde las peticiones de la interfaz (FastAPI las atiende
en hilos distintos), el hilo de copias automáticas y los trabajos. Una misma conexión de `sqlite3` usada desde dos hilos
a la vez falla con «InterfaceError: bad parameter or other API misuse»: le pasó al usuario el 2026-11-03 con varias
consultas simultáneas a `/api/autosave`. Aquí cada consulta se ejecuta y se lee entera dentro del candado (ningún cursor
queda a medias para otro hilo) y `with db:` mantiene el candado durante toda la transacción.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path


class Rows:
    """Resultado ya leído de una consulta (lo que se usaba del cursor: `fetchone` y `fetchall`)."""

    def __init__(self, rows: list[tuple]):
        self._rows = rows

    def fetchone(self) -> tuple | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple]:
        return list(self._rows)


class SafeConnection:
    def __init__(self, path: Path):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.RLock()

    def execute(self, sql: str, params: tuple | list = ()) -> Rows:
        with self._lock:
            return Rows(self._conn.execute(sql, params).fetchall())

    def __enter__(self) -> SafeConnection:
        self._lock.acquire()
        try:
            self._conn.__enter__()
        except BaseException:
            self._lock.release()
            raise
        return self

    def __exit__(self, *exc) -> bool:
        try:
            return bool(self._conn.__exit__(*exc))
        finally:
            self._lock.release()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
