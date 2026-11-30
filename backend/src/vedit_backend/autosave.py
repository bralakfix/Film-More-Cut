"""Copias automáticas del proyecto abierto (el «guardado automático» de la barra superior).

El proyecto ya se guarda con cada cambio: cada operación es una transacción en el `.vedit`. Esto añade, si el usuario
lo activa, una copia de seguridad cada N minutos mientras haya cambios, en `backups/<proyecto>/automaticas/`, con su
propia rotación: no desplaza las copias que se hacen al abrir el proyecto. Sirve si el archivo se daña o si hace falta
volver a un estado anterior al historial de deshacer.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_core.errors import VeditError

if TYPE_CHECKING:
    from .projects.store import Project
    from .workspace import Workspace

ENABLED_KEY = "autosave.enabled"
MINUTES_KEY = "autosave.minutes"
DEFAULT_MINUTES = 5
MIN_MINUTES, MAX_MINUTES = 1, 60
KEPT = 12  # una hora de copias a 5 min
CHECK_EVERY_S = 30
SUBFOLDER = "automaticas"


class AutosaveService:
    def __init__(self, ws: Workspace, clock: Callable[[], float] = time.monotonic):
        self.ws = ws
        self._clock = clock
        self._project_path: Path | None = None  # proyecto al que se refieren los dos campos siguientes
        self._last_copy_at = 0.0  # reloj del último punto de partida: apertura, activación o copia
        self._copied_version: int | None = None
        self.last_error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- Ajustes ---------------------------------------------------------------------------------
    def _get(self, key: str) -> str | None:
        row = self.ws._index.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def _set(self, key: str, value: str) -> None:
        with self.ws._index:
            self.ws._index.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def enabled(self) -> bool:
        return self._get(ENABLED_KEY) == "1"

    def minutes(self) -> int:
        raw = self._get(MINUTES_KEY)
        return int(raw) if raw and raw.isdigit() and MIN_MINUTES <= int(raw) <= MAX_MINUTES else DEFAULT_MINUTES

    def configure(self, enabled: bool | None = None, minutes: int | None = None) -> dict:
        if minutes is not None:
            if not MIN_MINUTES <= minutes <= MAX_MINUTES:
                raise VeditError(
                    "autosave.bad_interval", f"El intervalo de las copias va de {MIN_MINUTES} a {MAX_MINUTES} minutos."
                )
            self._set(MINUTES_KEY, str(minutes))
        if enabled is not None:
            if enabled and not self.enabled():
                self._last_copy_at = self._clock()  # el intervalo empieza a contar al activarlas
            self._set(ENABLED_KEY, "1" if enabled else "0")
        return self.status()

    # ---- Copias ----------------------------------------------------------------------------------
    def _folder(self, project: Project) -> Path:
        return self.ws.backups_dir / project.path.stem / SUBFOLDER

    def _copy(self, project: Project) -> Path:
        try:
            dest = project.backup(self.ws.backups_dir, SUBFOLDER, KEPT)
        except (OSError, sqlite3.Error) as exc:
            self.last_error = f"No se pudo guardar la copia automática: {exc}"
            raise VeditError("autosave.failed", self.last_error) from exc
        self.last_error = None
        self._last_copy_at = self._clock()
        self._copied_version = project.version
        return dest

    def tick(self) -> Path | None:
        """Hace la copia si toca: activadas, con proyecto abierto, con cambios desde la última y pasado el intervalo."""
        if not self.enabled():
            return None
        with self.ws.lock:
            project = self.ws.project
            if project is None:
                self._project_path = None
                return None
            if self._project_path != project.path:  # recién abierto: su estado ya está en la copia de apertura
                self._project_path = project.path
                self._last_copy_at = self._clock()
                self._copied_version = project.version
                return None
            if project.version == self._copied_version:
                return None
            if self._clock() - self._last_copy_at < self.minutes() * 60:
                return None
            return self._copy(project)

    def copy_now(self) -> dict:
        with self.ws.lock:
            self._copy(self.ws.require())
        return self.status()

    def status(self) -> dict:
        with self.ws.lock:
            project = self.ws.project
            folder = self._folder(project) if project else None
        copies = sorted(folder.glob("*.vedit")) if folder and folder.is_dir() else []
        last = None
        if copies:
            mtime = copies[-1].stat().st_mtime
            last = {"path": str(copies[-1]), "at": datetime.fromtimestamp(mtime, UTC).isoformat()}
        return {
            "enabled": self.enabled(),
            "minutes": self.minutes(),
            "kept": KEPT,
            "folder": str(folder) if folder else None,
            "copies": len(copies),
            "last_copy": last,
            "error": self.last_error,
        }

    # ---- Hilo ------------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="copias-automaticas", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(CHECK_EVERY_S):
            try:
                self.tick()
            except VeditError:
                pass  # queda en `last_error` y la barra superior lo muestra; se reintenta en la siguiente vuelta
