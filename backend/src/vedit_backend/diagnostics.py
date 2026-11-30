"""Registro automático de fallos, prueba de diagnóstico e informe para compartir (Fase 9c).

Todo fallo (de una petición, de una tarea, de la interfaz, del reproductor o de la ventana) se guarda solo en
`logs/fallos.jsonl` con qué ocurrió, dónde, el contexto (proyecto, tarea, medio) y la causa probable. La prueba de
diagnóstico comprueba de verdad lo que suele fallar (carpetas, espacio, FFmpeg, GPU, modelos y cada medio del proyecto) y
el informe junta todo en un ZIP. Nada sale del equipo: son archivos locales.
"""

from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from vedit_ai.models.manager import USABLE

FAILURES_FILE = "fallos.jsonl"
MAX_BYTES = 2_000_000
BACKUPS = 3
REPEAT_LIMIT = 5  # iguales en REPEAT_WINDOW_S: a partir de ahí solo se cuentan
REPEAT_WINDOW_S = 60
SOURCES = ("backend", "job", "ui", "player", "electron", "selftest")
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_SECRET = re.compile(r"token|password|secret|authorization", re.IGNORECASE)

# Causa probable por código o por texto del mensaje: lo que el usuario necesita para actuar.
CAUSES: list[tuple[re.Pattern, str]] = [
    (
        re.compile(r"Maximum call stack size exceeded"),
        "Una lista enorme (por ejemplo los picos de la forma de onda de un video de horas) se pasó como argumentos y desbordó la pila del navegador.",
    ),
    (
        re.compile(r"MediaError.*code 4|MEDIA_ELEMENT_ERROR|SRC_NOT_SUPPORTED"),
        "El navegador no pudo abrir o decodificar ese video: formato o códec no admitido, archivo dañado, o el servicio local no respondió a tiempo (conexiones agotadas).",
    ),
    (
        re.compile(r"MediaError.*code 3|DECODE"),
        "Falló la decodificación de un fragmento: archivo dañado o problema del decodificador de este equipo.",
    ),
    (
        re.compile(r"MediaError.*code 2|NETWORK"),
        "Se cortó la descarga del video desde el servicio local (se agotaron las conexiones o el servicio estaba ocupado).",
    ),
    (
        re.compile(r"^media\.offline|media_missing|No se encuentra el archivo"),
        "El archivo original no está en su ruta: se movió, se renombró o el disco está desconectado.",
    ),
    (re.compile(r"^media\.changed"), "El archivo original cambió desde que se importó (se editó o se reemplazó)."),
    (re.compile(r"^models\.not_installed"), "Falta descargar un modelo desde el panel de modelos."),
    (re.compile(r"^models\.no_space|no hay espacio|No hay espacio"), "No hay espacio suficiente en el disco."),
    (
        re.compile(r"^models\.network|sin conexión"),
        "No hay conexión a internet (solo se necesita para descargar modelos).",
    ),
    (
        re.compile(r"^job\.crashed"),
        "Una tarea terminó con un error inesperado del programa: el detalle y la pila están en el registro.",
    ),
    (
        re.compile(r"^export\.|^render\."),
        "La exportación falló: revisa el detalle (FFmpeg) y el espacio libre del disco de exportación.",
    ),
    (
        re.compile(r"cuda|CUDA|out of memory|OutOfMemory", re.IGNORECASE),
        "Falta memoria de la GPU: otro programa (un juego, por ejemplo) puede estar ocupándola.",
    ),
    (
        re.compile(r"ERR_FAILED|Failed to fetch|NetworkError"),
        "No hubo respuesta del servicio local: puede estar ocupado, reiniciándose o haberse detenido.",
    ),
]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _clip(value, limit: int) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def clean_context(ctx: dict | None, depth: int = 0) -> dict:
    """Contexto sin secretos y de tamaño acotado (nunca el documento del proyecto ni cabeceras)."""
    out: dict = {}
    for k, v in (ctx or {}).items():
        if _SECRET.search(str(k)):
            continue
        if isinstance(v, dict) and depth < 3:
            out[str(k)] = clean_context(v, depth + 1)
        elif isinstance(v, list):
            out[str(k)] = [_clip(x, 200) if not isinstance(x, int | float | bool) else x for x in v[:20]]
        elif isinstance(v, int | float | bool) or v is None:
            out[str(k)] = v
        else:
            out[str(k)] = _clip(v, 500)
    return out


def explain(code: str | None, message: str, detail: str | None = None) -> str | None:
    text = " ".join(filter(None, [code, message, detail]))
    for pattern, cause in CAUSES:
        if pattern.search(code or "") or pattern.search(text):
            return cause
    return None


class FailureLog:
    """`logs/fallos.jsonl`: un fallo por línea. Rotativo (2 MB × 3), seguro entre hilos y sin repetir sin límite."""

    def __init__(self, logs_dir: Path, base_context: Callable[[], dict] = dict):
        self.dir = logs_dir
        self.path = logs_dir / FAILURES_FILE
        self._base_context = base_context
        self._lock = threading.Lock()
        self._seen: dict[tuple, list] = {}  # clave -> [inicio de ventana, cuántos, suprimidos]

    def record(
        self,
        source: str,
        message: str,
        *,
        code: str | None = None,
        detail: str | None = None,
        stack: str | None = None,
        context: dict | None = None,
        level: str = "error",
    ) -> dict | None:
        if source not in SOURCES:
            source = "ui"
        key = (source, code, _clip(message, 120))
        now = time.monotonic()
        with self._lock:
            seen = self._seen.get(key)
            suppressed = 0
            if seen and now - seen[0] < REPEAT_WINDOW_S:
                seen[1] += 1
                if seen[1] > REPEAT_LIMIT:
                    seen[2] += 1
                    return None
            else:
                suppressed = seen[2] if seen else 0
                self._seen[key] = [now, 1, 0]
            try:
                base = clean_context(self._base_context())
            except Exception:  # noqa: BLE001 - el contexto nunca debe impedir registrar el fallo
                base = {"contexto": "no disponible"}
            entry = {
                "id": uuid.uuid4().hex[:12],
                "ts": _now(),
                "level": level,
                "source": source,
                "code": code,
                "message": _clip(message, 600),
                "cause": explain(code, message, detail),
                "detail": _clip(detail, 4000) if detail else None,
                "stack": _clip(stack, 8000) if stack else None,
                "context": {**base, **clean_context(context)},
            }
            if suppressed:
                entry["repeated_before"] = suppressed
            self._write(entry)
            return entry

    def record_exception(self, source: str, exc: BaseException, **kw) -> dict | None:
        stack = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        return self.record(source, f"{type(exc).__name__}: {exc}", stack=stack, **kw)

    def _write(self, entry: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and self.path.stat().st_size > MAX_BYTES:
            for i in range(BACKUPS, 0, -1):
                older = self.dir / f"fallos.{i}.jsonl"
                newer = self.path if i == 1 else self.dir / f"fallos.{i - 1}.jsonl"
                if newer.exists():
                    older.unlink(missing_ok=True)
                    newer.replace(older)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def recent(self, limit: int = 100, level: str | None = None, since: str | None = None) -> list[dict]:
        files = [self.path, *(self.dir / f"fallos.{i}.jsonl" for i in range(1, BACKUPS + 1))]
        out: list[dict] = []
        for f in files:
            if not f.is_file():
                continue
            for line in reversed(f.read_text(encoding="utf-8", errors="replace").splitlines()):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if (level and e.get("level") != level) or (since and e.get("ts", "") < since):
                    continue
                out.append(e)
                if len(out) >= limit:
                    return out
        return out

    def remove(self, failure_id: str) -> bool:
        """Quita una sola entrada (p. ej. la de prueba que deja la autoprueba) sin tocar las demás. Devuelve si estaba."""
        found = False
        with self._lock:
            for f in [self.path, *(self.dir / f"fallos.{i}.jsonl" for i in range(1, BACKUPS + 1))]:
                if not f.is_file():
                    continue
                lines = f.read_text(encoding="utf-8").splitlines(keepends=True)
                kept = []
                for line in lines:
                    try:
                        same = json.loads(line).get("id") == failure_id
                    except ValueError:
                        same = False  # una línea dañada se conserva tal cual
                    found = found or same
                    if not same:
                        kept.append(line)
                if len(kept) != len(lines):
                    f.write_text("".join(kept), encoding="utf-8")
        return found

    def clear(self) -> int:
        n = 0
        for f in [self.path, *(self.dir / f"fallos.{i}.jsonl" for i in range(1, BACKUPS + 1))]:
            if f.is_file():
                n += 1
                f.unlink()
        with self._lock:
            self._seen.clear()
        return n


def failures_from_job(failures: FailureLog) -> Callable[[dict, dict | None, str | None], None]:
    """Gancho de la cola de tareas: cada tarea que falla queda registrada con su tipo, medio y causa."""

    def on_failure(job: dict, error: dict | None, stack: str | None) -> None:
        params = job.get("params") or {}
        keep = {k: v for k, v in params.items() if isinstance(v, str | int | float | bool) and k not in ("document",)}
        failures.record(
            "job",
            (error or {}).get("user_message") or "La tarea falló",
            code=(error or {}).get("code"),
            detail=(error or {}).get("detail"),
            stack=stack,
            context={"job": {"id": job.get("id"), "type": job.get("type"), "label": job.get("label")}, "params": keep},
        )

    return on_failure


# ---- Prueba de diagnóstico --------------------------------------------------------------------------------------------------


def _check(checks: list[dict], id_: str, name: str, fn: Callable[[], tuple[str, str, str | None]]) -> None:
    """Ejecuta una comprobación: devuelve (estado «ok»|«aviso»|«fallo», detalle, causa/qué hacer)."""
    t0 = time.perf_counter()
    try:
        status, detail, cause = fn()
    except Exception as exc:  # noqa: BLE001 - un fallo de la propia prueba se informa como fallo de esa comprobación
        status, detail, cause = "fallo", f"{type(exc).__name__}: {exc}", "La comprobación no pudo ejecutarse."
    checks.append(
        {
            "id": id_,
            "name": name,
            "status": status,
            "detail": detail,
            "cause": cause,
            "seconds": round(time.perf_counter() - t0, 2),
        }
    )


def _run(cmd: list, timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_NO_WINDOW,
    )


def run_selftest(ws, capabilities: dict, data_root: Path, failures: FailureLog | None = None) -> dict:
    """Comprobaciones reales de lo que suele fallar. Cada una dice si está bien, avisa o falla y qué hacer."""
    from vedit_engine import system
    from vedit_engine.media import ffmpeg
    from vedit_engine.media.probe import fingerprint

    checks: list[dict] = []

    def folders():
        bad = []
        for name in ("logs", "projects", "cache", "exports", "models"):
            d = data_root / name
            try:
                d.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=d, prefix=".diag-", delete=True):
                    pass
            except OSError as exc:
                bad.append(f"{name}: {exc}")
        return (
            (
                "fallo",
                "; ".join(bad),
                "No se puede escribir en esas carpetas: revisa permisos o que el disco no esté lleno o protegido.",
            )
            if bad
            else ("ok", str(data_root), None)
        )

    def disk():
        free = shutil.disk_usage(data_root).free / 2**30
        if free < 1:
            return "fallo", f"{free:.1f} GB libres", "Casi no queda espacio: exportar y descargar modelos fallará."
        if free < 5:
            return "aviso", f"{free:.1f} GB libres", "Queda poco espacio para exportar videos largos."
        return "ok", f"{free:.0f} GB libres", None

    def ffmpeg_ok():
        tools = ffmpeg.find_ffmpeg()
        out = _run([str(tools.ffmpeg), "-version"], 20).stdout.splitlines()[0]
        return "ok", out[:80], None

    def encode():
        tools = ffmpeg.find_ffmpeg()
        with tempfile.TemporaryDirectory(prefix="diag-") as d:
            out = Path(d) / "t.mp4"
            r = _run(
                [
                    str(tools.ffmpeg),
                    "-v",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=s=160x120:r=30:d=1",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(out),
                ],
                60,
            )
            if r.returncode != 0 or not out.is_file() or out.stat().st_size < 1000:
                return (
                    "fallo",
                    r.stderr[-300:],
                    "FFmpeg no pudo codificar un video de prueba: la exportación no funcionará.",
                )
        return "ok", "codifica y escribe un video de prueba", None

    def gpu():
        gpus = system.nvidia_gpus()
        if not gpus:
            return (
                "aviso",
                "sin GPU NVIDIA detectada",
                "Las funciones que usan la GPU (Whisper rápido, modelo de lenguaje, NVENC) irán por CPU.",
            )
        g = gpus[0]
        free = g["vram_total_mb"] - g["vram_used_mb"]
        if free < 1500:
            return (
                "aviso",
                f"{g['name']}: {free} MB de VRAM libres de {g['vram_total_mb']}",
                "Otro programa ocupa casi toda la memoria de la GPU (un juego, por ejemplo): la transcripción y el modelo de lenguaje caerán a la CPU o fallarán.",
            )
        return "ok", f"{g['name']}: {free} MB de VRAM libres", None

    def caps():
        bad = [c for c in capabilities["capabilities"] if c["status"] not in ("available", "planned")]
        if not bad:
            return "ok", f"{len(capabilities['capabilities'])} capacidades disponibles", None
        listing = "; ".join(f"{c['id']} ({c.get('reason') or c['status']})" for c in bad[:8])
        return "aviso", listing, "Hay funciones no disponibles; la causa de cada una va entre paréntesis."

    def models():
        listing = ws.speech.models.list()
        states = {m["id"]: m["status"]["state"] for m in listing}
        corrupt = [k for k, v in states.items() if v in ("corrupt", "partial")]
        # Una versión anterior completa (`outdated`) está instalada y se usa: no es un faltante (etapa 9).
        installed = [k for k, v in states.items() if v in USABLE]
        older = [k for k, v in states.items() if v == "outdated"]
        if corrupt:
            return (
                "fallo",
                ", ".join(corrupt),
                "Modelos dañados o a medias: vuelve a descargarlos o verifícalos desde el panel de modelos.",
            )
        detail = f"{len(installed)} modelos instalados, ninguno dañado"
        if older:
            detail += f" ({len(older)} en una versión anterior que sigue funcionando: {', '.join(older)})"
        return "ok", detail, None

    def failures_check():
        if failures is None:
            return "ok", "sin registro", None
        since = datetime.fromtimestamp(time.time() - 86400, UTC).isoformat()
        recent = failures.recent(500, level="error", since=since)
        if not recent:
            return "ok", "ningún fallo en las últimas 24 h", None
        counts: dict[str, int] = {}
        for e in recent:
            k = e.get("code") or e["message"][:50]
            counts[k] = counts.get(k, 0) + 1
        top = ", ".join(f"{k} ×{n}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1])[:5])
        return (
            "aviso",
            f"{len(recent)} fallos en las últimas 24 h: {top}",
            "Mira la lista de fallos: cada uno trae su causa probable.",
        )

    _check(checks, "folders", "Carpetas de datos escribibles", folders)
    _check(checks, "disk", "Espacio libre en el disco", disk)
    _check(checks, "ffmpeg", "FFmpeg", ffmpeg_ok)
    _check(checks, "encode", "Codificar un video de prueba", encode)
    _check(checks, "gpu", "GPU y memoria de video", gpu)
    _check(checks, "capabilities", "Capacidades del programa", caps)
    _check(checks, "models", "Modelos de IA", models)
    _check(checks, "failures", "Fallos recientes", failures_check)

    # Cada medio del proyecto abierto: existe, no cambió y se decodifica al principio, en medio y al final.
    with ws.lock:
        project = ws.project
        media = list(project.document["media"]) if project else []
    for m in media:
        name = Path(m["path"]).name

        def one(m=m):
            path = Path(m["path"])
            if not path.is_file():
                return (
                    "fallo",
                    "no se encuentra el archivo",
                    f"«{path}» no está en esa ruta: se movió, se renombró o el disco está desconectado.",
                )
            changed = fingerprint(path) != m["fingerprint"]
            if m["kind"] == "image":
                return (
                    ("aviso", "la imagen cambió desde que se importó", "Se editó o se reemplazó: vuelve a importarla.")
                    if changed
                    else ("ok", f"{path.stat().st_size / 2**20:.1f} MB", None)
                )
            dur = (m.get("duration") or 0) / 705_600_000
            problems, took = [], []
            for frac in (0.0, 0.5, 0.97):
                at = max(0.0, dur * frac - 0.5)
                t0 = time.perf_counter()
                r = _run(
                    [
                        str(ffmpeg.find_ffmpeg().ffmpeg),
                        "-v",
                        "error",
                        "-ss",
                        f"{at:.2f}",
                        "-i",
                        str(path),
                        "-t",
                        "1",
                        "-f",
                        "null",
                        "-",
                    ],
                    60,
                )
                took.append(time.perf_counter() - t0)
                if r.returncode != 0 or r.stderr.strip():
                    problems.append(f"{at:.0f} s: {(r.stderr.strip() or 'error')[:120]}")
            size = path.stat().st_size / 2**30
            note = f"{size:.2f} GB, {dur / 60:.0f} min, decodifica en {max(took):.1f} s"
            if problems:
                extra = " Además, el archivo cambió desde que se importó." if changed else ""
                return (
                    "fallo",
                    "; ".join(problems),
                    "Hay tramos que no se decodifican: el archivo puede estar dañado o incompleto (por ejemplo una grabación cortada)."
                    + extra,
                )
            if changed:
                return (
                    "aviso",
                    f"{note}; cambió desde que se importó",
                    "Se editó o se reemplazó: vuelve a importarlo para que los análisis y subtítulos coincidan.",
                )
            probe = m.get("probe") or {}
            if probe.get("needs_proxy") and not (ws.derived_path("proxy", m)):
                return (
                    "aviso",
                    f"{note}; sin copia de edición todavía",
                    "El visor necesita una copia reproducible (proxy) y aún se está generando o falló: mira las tareas.",
                )
            return "ok", note, None

        _check(checks, f"media:{m['id']}", f"Medio: {name}", one)

    worst = "ok"
    for c in checks:
        if c["status"] == "fallo":
            worst = "fallo"
        elif c["status"] == "aviso" and worst != "fallo":
            worst = "aviso"
    if failures is not None:
        for c in checks:
            if c["status"] == "fallo":
                failures.record(
                    "selftest",
                    f"{c['name']}: {c['detail']}",
                    code=f"selftest.{c['id'].split(':')[0]}",
                    detail=c["cause"],
                    context={"check": c["id"]},
                )
    return {"status": worst, "ran_at": _now(), "checks": checks, "platform": platform.platform()}


# ---- Informe ------------------------------------------------------------------------------------------------------------


def build_bundle(
    ws, failures: FailureLog, selftest: dict, system_info: dict, capabilities: dict, logs_dir: Path
) -> Path:
    """ZIP con todo lo necesario para entender un fallo (sin el proyecto ni los medios): se guarda en logs/."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = logs_dir / f"diagnostico-{stamp}.zip"
    logs_dir.mkdir(parents=True, exist_ok=True)
    with ws.lock:
        project = ws.project
        summary = None
        if project:
            doc = project.document
            summary = {
                "id": doc["id"],
                "name": doc["name"],
                "version": project.version,
                "settings": doc["settings"],
                "tracks": [
                    {"kind": t["kind"], "clips": len(t["clips"]), "locked": t.get("locked", False)}
                    for t in doc["timeline"]["tracks"]
                ],
                "media": [
                    {
                        "name": Path(m["path"]).name,
                        "kind": m["kind"],
                        "duration_s": round((m.get("duration") or 0) / 705_600_000, 1),
                        "probe": {
                            k: (m.get("probe") or {}).get(k)
                            for k in ("container", "video", "audio", "needs_proxy", "proxy_reason")
                        },
                    }
                    for m in doc["media"]
                ],
                "captions": len(doc.get("captions") or []),
            }
    jobs = ws.queue.list(None, limit=60)
    failed_jobs = [
        {k: j.get(k) for k in ("id", "type", "label", "status", "error", "started_at", "finished_at")}
        for j in jobs
        if j["status"] == "failed"
    ]
    readme = (
        "Informe de diagnóstico de Film-More-Cut.\n\n"
        "fallos.jsonl: cada fallo con su causa probable, detalle, pila y contexto.\n"
        "prueba.json: resultado de la prueba de diagnóstico.\nsistema.json y capacidades.json: equipo y funciones.\n"
        "proyecto.json: resumen del proyecto abierto (sin su contenido ni sus archivos).\n"
        "Los archivos .log son el registro del servicio (últimas líneas).\n\n"
        "Puede incluir rutas de tus archivos: revísalo antes de compartirlo.\n"
    )
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("LEEME.txt", readme)
        z.writestr("fallos.jsonl", "\n".join(json.dumps(e, ensure_ascii=False) for e in failures.recent(1000)))
        z.writestr("prueba.json", json.dumps(selftest, ensure_ascii=False, indent=2))
        z.writestr("sistema.json", json.dumps(system_info, ensure_ascii=False, indent=2, default=str))
        z.writestr("capacidades.json", json.dumps(capabilities, ensure_ascii=False, indent=2, default=str))
        z.writestr("proyecto.json", json.dumps(summary, ensure_ascii=False, indent=2, default=str))
        z.writestr("tareas-fallidas.json", json.dumps(failed_jobs, ensure_ascii=False, indent=2, default=str))
        for name in ("backend.log", "desktop-backend.out.log", "electron.log"):
            f = logs_dir / name
            if f.is_file():
                data = f.read_bytes()[-MAX_BYTES:]
                z.writestr(name, data)
    return out
