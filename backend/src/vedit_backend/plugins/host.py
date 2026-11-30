"""Ejecución aislada de plugins con código (herramientas de IA, exportadores).

Qué garantiza y qué NO (Windows no ofrece un sandbox real para Python sin herramientas adicionales):
- Solo se ejecuta un plugin que el usuario aprobó de forma explícita; la aprobación vale para ESE código (si cambia un
  archivo, hay que aprobar de nuevo).
- Se ejecuta en un subproceso aparte (`python -I -S`, sin los paquetes del editor) dentro de un objeto de trabajo de
  Windows (Job Object): límite de memoria, de tiempo y sin poder lanzar otros procesos. Al acabar o expirar, se mata.
- Recibe SOLO lo que sus permisos declarados permiten: el proyecto si pide `fs.read:project`, una carpeta de caché
  si pide `fs.write:cache`. Sin `network`, las conexiones de red se bloquean dentro del subproceso.
- Límite honesto: son controles de aislamiento de procesos y de aprobación, no una barrera de seguridad absoluta; un
  código malicioso podría leer archivos del disco o saltarse el bloqueo de red. Por eso hay que aprobarlo a mano.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
from ctypes import wintypes
from pathlib import Path

from vedit_core.errors import VeditError
from vedit_engine.plugins.registry import PluginRecord

DEFAULT_TIMEOUT_S = 30
DEFAULT_MEMORY_MB = 512
MAX_OUTPUT_BYTES = 2_000_000
RUNNER = Path(__file__).with_name("runner.py")


def code_digest(record: PluginRecord) -> str:
    """Huella del manifiesto y de todos los archivos de código del plugin (la aprobación se liga a ella)."""
    assert record.folder is not None
    h = hashlib.sha256()
    for path in sorted(record.folder.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            h.update(str(path.relative_to(record.folder)).encode())
            h.update(path.read_bytes())
    return h.hexdigest()


class Approvals:
    """Plugins con código aprobados por el usuario (config/plugin-approvals.json)."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def is_approved(self, record: PluginRecord) -> bool:
        entry = self._load().get(record.id)
        return bool(entry) and entry.get("digest") == code_digest(record)

    def approve(self, record: PluginRecord) -> None:
        with self._lock:
            data = self._load()
            data[record.id] = {"digest": code_digest(record), "permissions": record.manifest["permissions"]}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def revoke(self, plugin_id: str) -> None:
        with self._lock:
            data = self._load()
            data.pop(plugin_id, None)
            self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ---- Job Object de Windows ----------------------------------------------------------------------------------------


class _Limits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _Limits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


_LIMIT_ACTIVE_PROCESS = 0x8
_LIMIT_PROCESS_MEMORY = 0x100
_LIMIT_KILL_ON_CLOSE = 0x2000
_EXTENDED_LIMITS = 9


def _job_for(proc: subprocess.Popen, memory_mb: int):
    """Asigna el proceso a un Job Object con límite de memoria y un solo proceso activo. Devuelve el manejador."""
    if sys.platform != "win32":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = k32.CreateJobObjectW(None, None)
    info = _ExtendedLimits()
    info.BasicLimitInformation.LimitFlags = _LIMIT_ACTIVE_PROCESS | _LIMIT_PROCESS_MEMORY | _LIMIT_KILL_ON_CLOSE
    info.BasicLimitInformation.ActiveProcessLimit = 1
    info.ProcessMemoryLimit = memory_mb * 1024 * 1024
    if not k32.SetInformationJobObject(job, _EXTENDED_LIMITS, ctypes.byref(info), ctypes.sizeof(info)):
        raise OSError(ctypes.get_last_error(), "No se pudo configurar el objeto de trabajo")
    if not k32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle))):  # noqa: SLF001
        raise OSError(ctypes.get_last_error(), "No se pudo asignar el proceso al objeto de trabajo")
    return job


def _close_job(job) -> None:
    if job:
        ctypes.WinDLL("kernel32").CloseHandle(wintypes.HANDLE(job))


def _interpreter() -> str:
    """Intérprete base de Python (no el lanzador del entorno virtual, que crea un segundo proceso y se saltaría el
    límite de procesos del Job Object)."""
    base = Path(sys.base_prefix) / ("python.exe" if sys.platform == "win32" else "bin/python3")
    return str(base) if base.is_file() else sys.executable


def run_plugin(
    record: PluginRecord,
    approvals: Approvals,
    payload: dict,
    *,
    project: dict | None = None,
    timeout_s: float | None = None,
) -> dict:
    """Ejecuta el plugin y devuelve lo que responde (un objeto JSON). Lanza VeditError si no está aprobado, expira,
    supera la memoria o falla."""
    if record.entry.get("kind") != "python" or record.status not in ("needs_approval", "loaded"):
        raise VeditError("plugins.not_runnable", f"«{record.id}» no es un plugin con código utilizable.", record.id)
    if record.source == "user" and not approvals.is_approved(record):
        raise VeditError(
            "plugins.not_approved",
            f"«{record.id}» necesita tu aprobación antes de ejecutarse (o cambió desde que lo aprobaste).",
            record.id,
        )
    assert record.folder is not None
    perms = set(record.manifest["permissions"])
    limit_s = timeout_s or record.entry.get("timeout_s", DEFAULT_TIMEOUT_S)
    memory_mb = record.entry.get("max_memory_mb", DEFAULT_MEMORY_MB)
    with tempfile.TemporaryDirectory(prefix="plugin-") as work:
        request = {
            "module": record.entry["module"],
            "payload": payload,
            "permissions": sorted(perms),
            "project": project if "fs.read:project" in perms else None,
            "cache_dir": work if "fs.write:cache" in perms else None,
        }
        proc = subprocess.Popen(
            [_interpreter(), "-I", "-S", "-X", "utf8", str(RUNNER), str(record.folder)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=work,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        job = None
        try:
            job = _job_for(proc, memory_mb)
            try:
                out, err = proc.communicate(json.dumps(request).encode("utf-8"), timeout=limit_s)
            except subprocess.TimeoutExpired as exc:
                proc.kill()
                proc.communicate()
                raise VeditError(
                    "plugins.timeout", f"«{record.id}» tardó más de {limit_s:g} s y se detuvo.", record.id
                ) from exc
        finally:
            if proc.poll() is None:
                proc.kill()
            _close_job(job)
    if len(out) > MAX_OUTPUT_BYTES:
        raise VeditError("plugins.output_too_big", f"«{record.id}» devolvió demasiados datos.", record.id)
    if proc.returncode != 0:
        tail = err.decode("utf-8", "replace").strip().splitlines()[-1:] or [f"código {proc.returncode}"]
        raise VeditError("plugins.failed", f"«{record.id}» falló: {tail[0][:300]}", record.id)
    try:
        result = json.loads(out.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise VeditError("plugins.bad_output", f"«{record.id}» no devolvió JSON válido.", record.id) from exc
    if not isinstance(result, dict):
        raise VeditError("plugins.bad_output", f"«{record.id}» debe devolver un objeto JSON.", record.id)
    return result
