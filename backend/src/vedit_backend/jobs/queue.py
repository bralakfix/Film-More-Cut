"""Cola de trabajos (M17): persistente en SQLite, con recursos limitados, progreso, ETA,
cancelación segura y recuperación tras un cierre inesperado.

Los trabajos pesados delegan en subprocesos (FFmpeg): cancelar = matar ese subproceso.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import subprocess
import threading
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from vedit_core.errors import VeditError

log = logging.getLogger(__name__)

DEFAULT_CAPACITY = {"cpu_heavy": 2, "gpu": 1, "disk_io": 2}
# Recursos que consumen memoria de verdad: antes de empezar uno mientras otro sigue en marcha se comprueba la RAM libre
# (etapa 13 del plan A–H). Si no llega al mínimo, el trabajo espera en cola en vez de arrancar y fallar por memoria.
MEMORY_BOUND = ("cpu_heavy", "gpu")
WAITING_MEMORY = "Esperando memoria libre…"


def _available_ram_mb() -> int:
    import psutil

    return int(psutil.virtual_memory().available / 2**20)


class JobCancelled(Exception):
    pass


@dataclass(frozen=True)
class JobType:
    handler: Callable[[JobContext, dict], dict | None]
    resumable: bool = False
    # Reintentar (etapa 1 del plan A–H): recibe el trabajo terminado y vuelve a pedirlo por el MISMO camino que la
    # primera vez (la función `start_*` del servicio), que valida otra vez proyecto, archivos, modelos y recursos y
    # encola un trabajo nuevo. Solo lo tienen los tipos cuya seguridad se comprobó uno a uno; el resto, None.
    retry: Callable[[dict], dict] | None = None


RETRYABLE_STATUS = ("failed", "cancelled")


class JobContext:
    def __init__(self, queue: JobQueue, job_id: str):
        self._queue = queue
        self.job_id = job_id
        self.cancel_event = threading.Event()
        self._procs: list[subprocess.Popen] = []
        self._lock = threading.Lock()

    def progress(self, fraction: float, message: str | None = None) -> None:
        self.check()
        self._queue._progress(self.job_id, fraction, message)

    def on_process(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._procs.append(proc)
            if self.cancel_event.is_set():
                proc.kill()

    def check(self) -> None:
        if self.cancel_event.is_set():
            raise JobCancelled()

    def _cancel(self) -> None:
        self.cancel_event.set()
        with self._lock:
            for p in self._procs:
                if p.poll() is None:
                    p.kill()


def _now() -> str:
    return datetime.now(UTC).isoformat()


class JobQueue:
    def __init__(
        self,
        db_path: Path,
        types: dict[str, JobType],
        capacity: dict[str, int] | None = None,
        workers: int = 4,
        listener: Callable[[dict], None] | None = None,
    ):
        self._types = types
        self.on_failure: Callable[[dict, dict | None, str | None], None] | None = None  # registro de fallos
        self._capacity = dict(DEFAULT_CAPACITY | (capacity or {}))
        self._in_use = dict.fromkeys(self._capacity, 0)
        self._held: dict[str, dict] = {}  # lo que reservó cada trabajo en marcha (se libera eso mismo)
        self._listener = listener
        self._cv = threading.Condition()
        self._retry_lock = threading.Lock()
        self._running: dict[str, JobContext] = {}
        self._started: dict[str, float] = {}
        self._stopping = False
        # Espera por memoria (etapa 13): 0 = desactivada. Lo fija el perfil del equipo (HardwareService.apply).
        self._min_free_ram_mb = 0
        self._free_ram_mb: Callable[[], int] = _available_ram_mb
        self._waiting_memory: set[str] = set()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        # Una conexión compartida entre hilos: todo acceso pasa por _sql, protegido por un lock.
        self._db = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
        self._db_lock = threading.RLock()
        self._sql("PRAGMA journal_mode=WAL")
        self._sql("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, seq INTEGER, data TEXT NOT NULL)")
        self._recover()
        self._threads = [
            threading.Thread(target=self._worker, daemon=True, name=f"job-worker-{i}") for i in range(workers)
        ]
        for t in self._threads:
            t.start()

    # ---- API pública ---------------------------------------------------------------------------
    def submit(
        self,
        type_: str,
        params: dict,
        *,
        project_id: str | None = None,
        resources: dict | None = None,
        cache_key: str | None = None,
        label: str | None = None,
    ) -> dict:
        if type_ not in self._types:
            raise VeditError("job.unknown_type", f"Tipo de trabajo desconocido: {type_}")
        for name in resources or {}:
            if self._capacity.get(name, 0) <= 0:
                raise VeditError("job.resources", f"Recurso no disponible: {name}")
        if label:
            params = {**params, "label": label}  # la UI muestra este nombre aunque el mensaje de estado cambie
        with self._cv:
            if cache_key:
                for job in self._load_active():
                    if job.get("cache_key") == cache_key:
                        return job  # mismo trabajo ya pendiente: no se duplica
            job = {
                "id": uuid.uuid4().hex[:12],
                "type": type_,
                "project_id": project_id,
                "status": "queued",
                "created_at": _now(),
                "started_at": None,
                "finished_at": None,
                "params": params,
                "progress": 0.0,
                "eta_s": None,
                "message": label,
                "resources": resources or {},
                "checkpoint": None,
                "cache_key": cache_key,
                "result": None,
                "error": None,
                "retryable": self._types[type_].retry is not None,
            }
            self._save(job)
            self._cv.notify_all()
        self._emit(job)
        return job

    def get(self, job_id: str) -> dict | None:
        rows = self._sql("SELECT data FROM jobs WHERE id=?", (job_id,))
        return json.loads(rows[0][0]) if rows else None

    def list(self, project_id: str | None = None, limit: int = 200) -> list[dict]:
        rows = self._sql("SELECT data FROM jobs ORDER BY seq DESC LIMIT ?", (limit,))
        jobs = [json.loads(r[0]) for r in rows]
        return [j for j in jobs if project_id is None or j["project_id"] == project_id]

    def cancel(self, job_id: str) -> dict | None:
        with self._cv:
            job = self.get(job_id)
            if not job or job["status"] in ("done", "failed", "cancelled"):
                return job
            if job["status"] == "queued":
                job.update(status="cancelled", finished_at=_now(), message="Cancelado antes de empezar")
                self._save(job)
            else:
                job.update(status="cancelling", message="Cancelando…")
                self._save(job)
                ctx = self._running.get(job_id)
                if ctx:
                    ctx._cancel()
        self._emit(job)
        return job

    def retry(self, job_id: str, guard: Callable[[dict], None] | None = None) -> dict:
        """Vuelve a pedir un trabajo fallido o cancelado. El original no cambia salvo `retried_by` (para no reintentarlo
        dos veces); el nuevo lleva `retry_of`. `guard(job)` hace las comprobaciones del llamador (p. ej. que su proyecto
        siga abierto) y lanza VeditError si no se puede.

        No se llama al servicio con `_cv` tomado: `start_*` toma el lock del proyecto y luego `_cv` (en `submit`); al
        revés habría un interbloqueo. `_retry_lock` evita que dos clics seguidos creen dos trabajos."""
        with self._retry_lock:
            old = self.get(job_id)
            if old is None:
                raise VeditError("job.unknown", "Esa tarea no existe.")
            jt = self._types.get(old["type"])
            if jt is None or jt.retry is None:
                raise VeditError(
                    "job.not_retryable", "Esta tarea no se puede reintentar desde aquí: vuelve a lanzarla desde su panel."
                )
            if old["status"] not in RETRYABLE_STATUS:
                raise VeditError("job.not_finished", "Solo se reintentan las tareas que fallaron o se cancelaron.")
            if old.get("retried_by"):
                raise VeditError("job.already_retried", "Esta tarea ya se reintentó: sigue la tarea nueva en la lista.")
            if guard is not None:
                guard(old)
            active_before = {j["id"] for j in self._load_active()}
            new = jt.retry(old)
            if new["id"] in active_before:
                return new  # ya había un trabajo igual pendiente (misma clave de caché): no es un reintento nuevo
            with self._cv:
                new = self.get(new["id"]) or new
                new["retry_of"] = old["id"]
                self._save(new)
                old = self.get(old["id"]) or old
                old["retried_by"] = new["id"]
                self._save(old)
        self._emit(new)
        self._emit(old)
        return new

    def wait(self, job_id: str, timeout: float = 60) -> dict:
        deadline = time.monotonic() + timeout
        with self._cv:
            while True:
                job = self.get(job_id)
                if job and job["status"] in ("done", "failed", "cancelled"):
                    return job
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(job_id)
                self._cv.wait(min(remaining, 0.2))

    def shutdown(self, timeout: float = 10) -> None:
        with self._cv:
            self._stopping = True
            for ctx in self._running.values():
                ctx._cancel()
            self._cv.notify_all()
        for t in self._threads:
            t.join(timeout)
        with self._db_lock:
            self._db.close()

    # ---- Interno -------------------------------------------------------------------------------
    def _sql(self, query: str, args: tuple = ()) -> list[tuple]:
        with self._db_lock:
            return self._db.execute(query, args).fetchall()

    def _save(self, job: dict) -> None:
        self._sql(
            "INSERT INTO jobs(id, seq, data) VALUES(?, (SELECT COALESCE(MAX(seq),0)+1 FROM jobs), ?) "
            "ON CONFLICT(id) DO UPDATE SET data=excluded.data",
            (job["id"], json.dumps(job)),
        )

    def _load_active(self) -> list[dict]:
        rows = self._sql("SELECT data FROM jobs ORDER BY seq")
        return [j for j in (json.loads(r[0]) for r in rows) if j["status"] in ("queued", "running", "cancelling")]

    def _recover(self) -> None:
        """Trabajos que quedaron sin terminar al cerrarse la app. Los reanudables (miniaturas, formas de onda, proxys,
        descargas) siguen. Los demás no se lanzan solos al abrirla: el que estaba en marcha queda como interrumpido y el
        que esperaba en la cola, como cancelado. Antes, una exportación que quedó en cola se ponía a trabajar al abrir la
        app sin que nadie la pidiera (p. ej. vistas previas de 2 h 44 min por CPU)."""
        for job in self._load_active():
            jt = self._types.get(job["type"])
            if job["status"] == "queued":
                if jt and jt.resumable:
                    continue
                job.update(
                    status="cancelled",
                    finished_at=_now(),
                    eta_s=None,
                    message="No se empezó: la aplicación se cerró antes. Vuelve a pedirlo si aún lo necesitas.",
                )
                self._save(job)
                continue
            if job["status"] == "running" and jt and jt.resumable:
                job.update(status="queued", progress=0.0, eta_s=None, message="Reanudado tras un cierre inesperado")
            else:
                job.update(
                    status="failed",
                    finished_at=_now(),
                    error={
                        "code": "job.interrupted",
                        "user_message": "El trabajo se interrumpió porque la aplicación se cerró.",
                        "detail": "",
                    },
                )
            self._save(job)

    def set_capacity(self, name: str, amount: int) -> None:
        """Cambia el cupo de un recurso (perfil del equipo, ADR-0017). Los trabajos en marcha siguen; los de la cola
        entran según el cupo nuevo."""
        with self._cv:
            self._capacity[name] = max(1, int(amount))
            self._in_use.setdefault(name, 0)
            self._cv.notify_all()

    def set_min_free_ram(self, mb: int) -> None:
        """RAM libre mínima (MB) para arrancar un trabajo pesado mientras otro sigue en marcha. 0 la desactiva."""
        with self._cv:
            self._min_free_ram_mb = max(0, int(mb))
            self._cv.notify_all()

    def _memory_ok(self, resources: dict) -> bool:
        """Un trabajo pesado espera si ya hay otro pesado en marcha y la RAM libre no llega al mínimo. Si no hay nada
        en marcha arranca siempre: esperar a que se libere memoria que no ocupa ningún trabajo nuestro no terminaría."""
        if self._min_free_ram_mb <= 0 or not any(resources.get(k) for k in MEMORY_BOUND):
            return True
        if not any(self._in_use.get(k, 0) for k in MEMORY_BOUND):
            return True
        try:
            return self._free_ram_mb() >= self._min_free_ram_mb
        except Exception:  # noqa: BLE001 - sin lectura de memoria no se bloquea la cola
            return True

    def _need(self, resources: dict) -> dict:
        """Lo que se reserva de verdad: pedir más que el cupo entero (p. ej. «toda la CPU» = 2 en un equipo con un solo
        hueco pesado) es pedir el cupo entero."""
        return {k: min(v, self._capacity.get(k, 0)) for k, v in resources.items()}

    def _fits(self, resources: dict) -> bool:
        need = self._need(resources)
        return all(self._in_use.get(k, 0) + v <= self._capacity.get(k, 0) for k, v in need.items())

    def _take(self) -> dict | None:
        for job in self._load_active():
            if job["status"] != "queued" or not self._fits(job["resources"]):
                continue
            if self._memory_ok(job["resources"]):
                self._waiting_memory.discard(job["id"])
                return job
            if job["id"] not in self._waiting_memory:  # se avisa una vez, no en cada vuelta de la espera
                self._waiting_memory.add(job["id"])
                job["message"] = WAITING_MEMORY
                self._save(job)
                self._emit(job)
        return None

    def _worker(self) -> None:
        while True:
            with self._cv:
                job = None
                while not self._stopping and (job := self._take()) is None:
                    self._cv.wait(0.5)
                if self._stopping:
                    return
                held = self._need(job["resources"])
                for k, v in held.items():
                    self._in_use[k] += v
                self._held[job["id"]] = held
                ctx = JobContext(self, job["id"])
                self._running[job["id"]] = ctx
                self._started[job["id"]] = time.monotonic()
                job.update(status="running", started_at=_now())
                if job.get("message") == WAITING_MEMORY:
                    job["message"] = job["params"].get("label")
                self._save(job)
            self._emit(job)
            self._execute(job, ctx)

    def _report_failure(self, job: dict, error: dict | None, stack: str | None) -> None:
        """Avisa al registro de fallos (si hay uno); un fallo del propio registro nunca tumba al trabajador."""
        if self.on_failure is None:
            return
        try:
            self.on_failure(job, error, stack)
        except Exception:  # noqa: BLE001
            log.exception("El registro de fallos falló")

    def _execute(self, job: dict, ctx: JobContext) -> None:
        result, error, status = None, None, "done"
        try:
            result = self._types[job["type"]].handler(ctx, job["params"])
            if ctx.cancel_event.is_set():
                status = "cancelled"
        except JobCancelled:
            status = "cancelled"
        except VeditError as exc:
            status, error = ("cancelled", None) if ctx.cancel_event.is_set() else ("failed", exc.to_dict())
            if status == "failed":
                self._report_failure(job, error, "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
        except Exception as exc:  # noqa: BLE001 - cualquier fallo queda registrado, no tumba el worker
            log.exception("Trabajo %s falló", job["id"])
            status = "cancelled" if ctx.cancel_event.is_set() else "failed"
            error = (
                None
                if status == "cancelled"
                else {
                    "code": "job.crashed",
                    "user_message": "Ocurrió un error inesperado al procesar la tarea.",
                    "detail": "".join(traceback.format_exception_only(exc)).strip(),
                }
            )
            if status == "failed":
                self._report_failure(job, error, "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
        with self._cv:
            job = self.get(job["id"]) or job
            job.update(status=status, finished_at=_now(), result=result, error=error, eta_s=None)
            if status == "done":
                job["progress"] = 1.0
            job["message"] = {"done": "Completado", "cancelled": "Cancelado", "failed": "Falló"}[status]
            self._save(job)
            for k, v in self._held.pop(job["id"], {}).items():
                self._in_use[k] -= v
            self._running.pop(job["id"], None)
            self._started.pop(job["id"], None)
            self._cv.notify_all()
        self._emit(job)

    def _progress(self, job_id: str, fraction: float, message: str | None) -> None:
        with self._cv:
            job = self.get(job_id)
            if not job or job["status"] != "running":
                return
            fraction = max(0.0, min(1.0, fraction))
            elapsed = time.monotonic() - self._started.get(job_id, time.monotonic())
            job["progress"] = fraction
            job["eta_s"] = round(elapsed / fraction * (1 - fraction), 1) if fraction > 0.02 else None
            if message:
                job["message"] = message
            self._save(job)
        self._emit(job)

    def _emit(self, job: dict) -> None:
        if self._listener:
            try:
                self._listener(job)
            except Exception:  # noqa: BLE001
                log.exception("Listener de trabajos falló")
