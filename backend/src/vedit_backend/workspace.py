"""Espacio de trabajo: proyecto abierto, importación de medios, derivados y cola de trabajos.

Un solo proyecto abierto a la vez. Todo acceso al proyecto pasa por `self.lock`.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import threading
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from vedit_core.errors import VeditError
from vedit_core.paths import get_paths
from vedit_core.timebase import FLICKS_PER_SECOND
from vedit_engine import animations, comments, system
from vedit_engine.cache import ContentCache, derived_key
from vedit_engine.graphics.export import electron_command
from vedit_engine.media import derived, ffmpeg
from vedit_engine.media.probe import fingerprint, probe
from vedit_engine.render import (
    ExportSettings,
    build_plan,
    get_profile,
    load_profiles,
    run_export,
    run_segmented_export,
    segment_cache,
    should_segment,
)
from vedit_engine.render.chapters import chapter_bar_scene, chapters_from_markers
from vedit_engine.render.estimate import bitrate_estimate, sample_estimate
from vedit_engine.render.excerpt import build_excerpt_plan, check_range
from vedit_engine.render.nested import plan_nested, render_nested
from vedit_engine.render.profiles import CPU_FALLBACK, HW_ENCODERS, delete_user_profile, save_user_profile
from vedit_engine.render.runner import check_space
from vedit_engine.render.snapshot import save_frame
from vedit_engine.timeline import apply_edit, apply_steps, edit_step
from vedit_engine.timeline.model import timeline_end

from .ai_edit import AiEditService
from .audio_service import AudioService
from .autosave import AutosaveService
from .color_service import ColorService
from .diarization_service import DiarizationService
from .events import EventHub
from .feedback_service import FeedbackService
from .graphics_service import GraphicsService
from .hardware_service import HardwareService
from .jobs.queue import JobContext, JobQueue, JobType
from .media_tools_service import MediaToolsService
from .memory_service import MemoryService
from .profile_service import ProfileService
from .projects.catalog import ProjectCatalog
from .projects.store import Project
from .proofread_service import ProofreadService
from .safe_db import SafeConnection
from .sections_service import SectionsService
from .subtitles import SubtitleService
from .translate_service import TranslateService
from .versions_service import VersionsService
from .vision_service import VisionService

DERIVED = {
    "thumbs": ("media.thumbs", ".jpg"),
    "waveform": ("media.waveform", ".json"),
    "proxy": ("media.proxy", None),
}


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Workspace:
    def __init__(
        self,
        data_dir: Path,
        events: EventHub,
        encoder_choice: Callable[[], str] | None = None,
        workers: int = 4,
        config_dir: Path | None = None,
        models_dir: Path | None = None,
        assets_dir: Path | None = None,
    ):
        paths = get_paths()
        self.data_dir = data_dir
        self.animations_dir = (config_dir or paths.config) / "animations" / "presets"
        self.projects_dir = data_dir / "projects"
        self.backups_dir = data_dir / "backups"
        self.temp_dir = data_dir / "temp"
        self.cache = ContentCache(data_dir / "cache" / "media")
        self.events = events
        self._encoder_choice = encoder_choice or (lambda: "libx264")
        self.lock = threading.RLock()
        self.project: Project | None = None
        (data_dir / "database").mkdir(parents=True, exist_ok=True)
        self._index = SafeConnection(data_dir / "database" / "app.db")  # compartida entre hilos: con candado
        with self._index:
            self._index.execute(
                "CREATE TABLE IF NOT EXISTS recent (path TEXT PRIMARY KEY, name TEXT NOT NULL, opened_at TEXT NOT NULL)"
            )
            self._index.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.speech = SubtitleService(
            self, config_dir or paths.config, models_dir or paths.models, assets_dir or paths.assets
        )
        self.ai = AiEditService(self, self.speech)
        self.audio = AudioService(self)
        self.color = ColorService(self, config_dir or paths.config)
        self.graphics = GraphicsService(self, paths.plugins, config_dir or paths.config)
        self.memory = MemoryService(self, data_dir / "memory")
        self.profiles = ProfileService(self, config_dir or paths.config)
        self.feedback = FeedbackService(self)
        self.vision = VisionService(self)
        self.diarization = DiarizationService(self)
        self.sections = SectionsService(self)
        self.versions = VersionsService(self)
        self.tools = MediaToolsService(self)
        self.proofread = ProofreadService(self)
        self.translate = TranslateService(self)
        self.autosave = AutosaveService(self)  # el hilo lo arranca el servicio (app.py), no las pruebas
        self.catalog = ProjectCatalog()
        self.queue = JobQueue(
            data_dir / "database" / "jobs.db",
            {
                "media.thumbs": JobType(self._job_thumbs, resumable=True),
                "media.waveform": JobType(self._job_waveform, resumable=True),
                "media.proxy": JobType(self._job_proxy, resumable=True),
                "render.export": JobType(self._job_export, retry=self._retry_export),
                "render.estimate": JobType(self._job_estimate),
                "render.preview": JobType(self._job_preview),
                **self.speech.job_types(),
                **self.audio.job_types(),
                **self.ai.job_types(),
                **self.graphics.job_types(),
                **self.feedback.job_types(),
                **self.vision.job_types(),
                **self.diarization.job_types(),
                **self.sections.job_types(),
                **self.versions.job_types(),
                **self.tools.job_types(),
                **self.proofread.job_types(),
                **self.translate.job_types(),
            },
            workers=workers,
            listener=lambda job: events.publish({"type": "job", "job": job}),
        )
        # Perfil del equipo (ADR-0017): si el usuario lo fijó, se aplica ya; el automático, al detectar (app.py).
        self.hardware = HardwareService(self)
        self.hardware.apply()

    def get_setting(self, key: str) -> str | None:
        row = self._index.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_setting(self, key: str, value: str | None) -> None:
        with self._index:
            if value is None:
                self._index.execute("DELETE FROM settings WHERE key=?", (key,))
            else:
                self._index.execute(
                    "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value),
                )

    def shutdown(self) -> None:
        self.autosave.stop()
        self.queue.shutdown()
        with self.lock:
            if self.project:
                self.project.close()
                self.project = None
        self.memory.close()
        self._index.close()

    # ---- Proyectos -------------------------------------------------------------------------------
    def recent(self) -> list[dict]:
        rows = self._index.execute(
            "SELECT path, name, opened_at FROM recent ORDER BY opened_at DESC LIMIT 20"
        ).fetchall()
        return [{"path": p, "name": n, "opened_at": t, "exists": Path(p).is_file()} for p, n, t in rows]

    def create_project(self, name: str, settings: dict | None = None) -> dict:
        with self.lock:
            self._close()
            self.project = Project.create(self.projects_dir, name, settings)
            self._remember()
            return self.state()

    # ---- Catálogo de proyectos locales (pantalla de inicio) --------------------------------------
    def _catalog_paths(self) -> dict[str, str]:
        """Los `.vedit` de la carpeta de proyectos y los recientes de fuera de ella: {ruta: «folder» | «recent»}."""
        paths = {str(p.resolve()): "folder" for p in sorted(self.projects_dir.glob("*/*.vedit"))}
        for r in self.recent():
            paths.setdefault(str(Path(r["path"]).resolve()), "recent")
        return paths

    def local_projects(self) -> list[dict]:
        recent_at = {str(Path(r["path"]).resolve()): r["opened_at"] for r in self.recent()}
        with self.lock:
            current = str(self.project.path.resolve()) if self.project else None
        out = []
        for path, source in self._catalog_paths().items():
            info, thumb = self.catalog.describe(Path(path))
            out.append({
                **info, "source": source, "opened_at": recent_at.get(path), "is_open": path == current,
                "has_thumb": self._thumb_file(thumb) is not None, "thumb_kind": (thumb or {}).get("kind"),
            })  # fmt: skip
        return out

    def project_thumb(self, path: str) -> Path:
        """Miniatura (tira de fotogramas de la caché) del primer clip visual de un proyecto del catálogo."""
        key = str(Path(path).resolve())
        if key not in self._catalog_paths():
            raise VeditError("projects.unknown", "Ese proyecto no está en la lista de proyectos locales.")
        _, thumb = self.catalog.describe(Path(key))
        found = self._thumb_file(thumb)
        if not found:
            raise VeditError("projects.no_thumb", "Ese proyecto no tiene miniatura.")
        return found

    def forget_recent(self, path: str) -> None:
        """Quita un proyecto de la lista de recientes (no toca el archivo). La ruta se guardó tal como se abrió."""
        target = str(Path(path).resolve())
        rows = self._index.execute("SELECT path FROM recent").fetchall()
        with self._index:
            for (p,) in rows:
                if str(Path(p).resolve()) == target:
                    self._index.execute("DELETE FROM recent WHERE path=?", (p,))

    def _thumb_file(self, thumb: dict | None) -> Path | None:
        if not thumb or not thumb.get("fingerprint"):
            return None
        return self.derived_path("thumbs", thumb)

    def open_project(self, path: str) -> dict:
        with self.lock:
            self._close()
            self.project = Project.open(Path(path), backups_dir=self.backups_dir)
            self._remember()
            self._ensure_derived()
            return self.state()

    def close_project(self) -> None:
        with self.lock:
            self._close()
        self.events.publish({"type": "project", "state": None})

    def _close(self) -> None:
        if self.project:
            for job in self.queue.list(self.project.document["id"]):
                if job["status"] in ("queued", "running"):
                    self.queue.cancel(job["id"])
            self.project.close()
            self.project = None

    def _remember(self) -> None:
        assert self.project
        with self._index:
            self._index.execute(
                "INSERT INTO recent(path, name, opened_at) VALUES(?,?,?) "
                "ON CONFLICT(path) DO UPDATE SET name=excluded.name, opened_at=excluded.opened_at",
                (str(self.project.path), self.project.document["name"], _now()),
            )

    def require(self) -> Project:
        if not self.project:
            raise VeditError("project.none", "No hay ningún proyecto abierto.")
        return self.project

    def state(self) -> dict:
        p = self.require()
        can_undo, can_redo = p.can_undo_redo()
        return {
            "path": str(p.path),
            "version": p.version,
            "document": p.document,
            "can_undo": can_undo,
            "can_redo": can_redo,
        }

    def _changed(self) -> dict:
        state = self.state()
        self.events.publish({"type": "project", "version": state["version"]})
        return state

    def undo(self) -> dict:
        with self.lock:
            self.require().undo()
            return self._changed()

    def redo(self) -> dict:
        with self.lock:
            self.require().redo()
            return self._changed()

    # ---- Medios ----------------------------------------------------------------------------------
    def import_media(self, paths: list[str]) -> dict:
        imported, skipped, errors = [], [], []
        with self.lock:
            project = self.require()
            known = {m["fingerprint"]: m for m in project.document["media"]}
            for raw in paths:
                path = Path(raw)
                try:
                    if not path.is_absolute():
                        raise VeditError("media.relative_path", f"Se necesita una ruta absoluta: {raw}")
                    info = probe(path)
                    fp = fingerprint(path)
                except VeditError as exc:
                    errors.append({"path": raw, **exc.to_dict()})
                    continue
                if fp in known:
                    skipped.append({"path": raw, "reason": "Ya está en el proyecto", "media_id": known[fp]["id"]})
                    continue
                media = {
                    "id": uuid.uuid4().hex[:12],
                    "path": str(path.resolve()),
                    "kind": info["kind"],
                    "fingerprint": fp,
                    "probe": info,
                    "origin": "user",
                }
                if info["duration"] is not None:
                    media["duration"] = info["duration"]
                project.apply("media.add", f"Importar {path.name}", [{"op": "add", "path": "/media/-", "value": media}])
                known[fp] = media
                imported.append(media)
                self._schedule_derived(media)
            state = self._changed() if imported else self.state()
        return {"imported": imported, "skipped": skipped, "errors": errors, "version": state["version"]}

    def remove_media(self, media_id: str) -> dict:
        with self.lock:
            project = self.require()
            index = next((i for i, m in enumerate(project.document["media"]) if m["id"] == media_id), None)
            if index is None:
                raise VeditError("media.unknown", "Ese medio no está en el proyecto.")
            name = Path(project.document["media"][index]["path"]).name
            # Su audio limpio por modelo y sus vídeos invertidos se quitan con él: sin el original no tienen sentido.
            derived_of = [
                i
                for i, m in enumerate(project.document["media"])
                if media_id in (m.get("denoised_from"), m.get("reversed_from"))
            ]
            family = {media_id} | {project.document["media"][i]["id"] for i in derived_of}
            used = sum(
                1
                for t in project.document["timeline"]["tracks"]
                for c in t["clips"]
                if c.get("media_id") in family or (c.get("params") or {}).get("audio_from") in family
            )
            if used:
                raise VeditError(
                    "media.in_use",
                    f"«{name}» se usa en {used} clip{'s' if used > 1 else ''} de la línea de tiempo. "
                    "Elimina esos clips antes de quitar el medio.",
                )
            # Los subtítulos de ese medio se quitan en la misma operación (deshacer restaura ambos).
            patch = [
                {"op": "remove", "path": f"/captions/{i}"}
                for i in reversed(range(len(project.document.get("captions", []))))
                if project.document["captions"][i]["media_id"] == media_id
            ]
            gone = sorted([index, *derived_of], reverse=True)
            patch += [{"op": "remove", "path": f"/media/{i}"} for i in gone]
            project.apply("media.remove", f"Quitar {name}", patch)
            return self._changed()

    # ---- Relocalizar medios ausentes (Fase 10) ---------------------------------------------------
    RELOCATE_MAX_FILES = 50_000

    @staticmethod
    def _same_file(media: dict, info: dict, fp: str) -> bool:
        """¿Es el mismo archivo? La huella incluye la fecha: si cambió (copiado a otra unidad), basta con que coincidan
        tamaño, duración y formato de las pistas."""
        if fp == media["fingerprint"]:
            return True
        old = media.get("probe") or {}

        def shape(p: dict) -> tuple:
            v, a = p.get("video") or {}, p.get("audio") or {}
            return (p.get("size_bytes"), p.get("duration"), v.get("codec"), v.get("width"), v.get("height"),
                    a.get("codec"), a.get("channels"))  # fmt: skip

        return old.get("size_bytes") is not None and shape(old) == shape(info)

    def _relinked(self, media: dict, path: Path, info: dict, fp: str) -> dict:
        new = {**media, "path": str(path.resolve()), "fingerprint": fp, "probe": info}
        if info["duration"] is not None:
            new["duration"] = info["duration"]
        return new

    def relink_media(self, media_id: str, raw_path: str, allow_different: bool = False) -> dict:
        """Apunta un medio a su nueva ubicación. Si no parece el mismo archivo, solo con `allow_different` (sustituirlo
        por otro del mismo tipo); los clips deben seguir cabiendo en él (lo comprueba la validación del proyecto)."""
        path = Path(raw_path)
        if not path.is_absolute() or not path.is_file():
            raise VeditError("media.not_found", f"No existe el archivo: {raw_path}")
        info, fp = probe(path), fingerprint(path)
        with self.lock:
            project = self.require()
            index = next((i for i, m in enumerate(project.document["media"]) if m["id"] == media_id), None)
            if index is None:
                raise VeditError("media.unknown", "Ese medio no está en el proyecto.")
            media = project.document["media"][index]
            same = self._same_file(media, info, fp)
            if not same and not allow_different:
                raise VeditError(
                    "media.relink_mismatch",
                    f"«{path.name}» no parece el mismo archivo que «{Path(media['path']).name}» (tamaño, duración o "
                    "formato distintos). Si quieres sustituirlo por este, confírmalo.",
                )
            if info["kind"] != media["kind"]:
                raise VeditError(
                    "media.relink_kind", "El archivo nuevo debe ser del mismo tipo (vídeo, audio o imagen)."
                )
            new = self._relinked(media, path, info, fp)
            verb = "Relocalizar" if same else "Sustituir"
            project.apply(
                "media.relink",
                f"{verb} {Path(media['path']).name}",
                [{"op": "replace", "path": f"/media/{index}", "value": new}],
            )
            self._schedule_derived(new)
            state = self._changed()
        return {**state, "media_id": media_id, "same_file": same}

    def relocate_folder(self, raw_folder: str) -> dict:
        """Busca en una carpeta (y sus subcarpetas) los medios que faltan, por nombre y tamaño, y relocaliza en UNA
        operación los que sean el mismo archivo."""
        folder = Path(raw_folder)
        if not folder.is_absolute() or not folder.is_dir():
            raise VeditError("media.not_found", f"No existe la carpeta: {raw_folder}")
        with self.lock:
            missing = {
                m["id"]: m
                for m in self.require().document["media"]
                if not Path(m["path"]).is_file() and m.get("origin") == "user"
            }
        if not missing:
            return {"relinked": [], "not_found": [], "message": "No falta ningún medio."}
        wanted: dict[str, list[dict]] = {}
        for m in missing.values():
            wanted.setdefault(Path(m["path"]).name.lower(), []).append(m)
        found: dict[str, tuple[Path, dict, str]] = {}
        seen = 0
        for path in folder.rglob("*"):
            if not path.is_file():
                continue
            seen += 1
            if seen > self.RELOCATE_MAX_FILES:
                break
            for m in wanted.get(path.name.lower(), []):
                if m["id"] in found:
                    continue
                if (m.get("probe") or {}).get("size_bytes") not in (None, path.stat().st_size):
                    continue
                try:
                    info, fp = probe(path), fingerprint(path)
                except VeditError:
                    continue
                if info["kind"] == m["kind"] and self._same_file(m, info, fp):
                    found[m["id"]] = (path, info, fp)
        relinked: list[str] = []
        with self.lock:
            project = self.require()
            patch = []
            for i, m in enumerate(project.document["media"]):
                if m["id"] in found:
                    path, info, fp = found[m["id"]]
                    patch.append({"op": "replace", "path": f"/media/{i}", "value": self._relinked(m, path, info, fp)})
                    relinked.append(m["id"])
            if patch:
                project.apply("media.relink", f"Relocalizar {len(patch)} medio{'s' if len(patch) > 1 else ''}", patch)
                for m in project.document["media"]:
                    if m["id"] in found:
                        self._schedule_derived(m)
                self._changed()
        not_found = [Path(m["path"]).name for mid, m in missing.items() if mid not in found]
        return {"relinked": relinked, "not_found": not_found, "searched_files": min(seen, self.RELOCATE_MAX_FILES)}

    def media(self, media_id: str) -> dict:
        with self.lock:
            for m in self.require().document["media"]:
                if m["id"] == media_id:
                    return m
        raise VeditError("media.unknown", "Ese medio no está en el proyecto.")

    def _wanted(self, media: dict) -> list[str]:
        info = media["probe"]
        kinds = []
        if info["kind"] != "audio":
            kinds.append("thumbs")
        if info["audio"]:
            kinds.append("waveform")
        if info["needs_proxy"]:
            kinds.append("proxy")
        return kinds

    def _derived_key(self, kind: str, media: dict) -> tuple[str, str]:
        if kind == "thumbs":
            return derived_key("thumbs", media["fingerprint"], derived.THUMB_PARAMS, ffmpeg.version()), ".jpg"
        if kind == "waveform":
            return derived_key("waveform", media["fingerprint"], derived.WAVEFORM_PARAMS, ffmpeg.version()), ".json"
        ext = ".m4a" if media["kind"] == "audio" else ".mp4"
        enc = self._encoder_choice()
        height = self.hardware.tuning()["proxy_height"]
        return derived_key("proxy", media["fingerprint"], derived.proxy_params(enc, height), ffmpeg.version()), ext

    def derived_path(self, kind: str, media: dict) -> Path | None:
        key, ext = self._derived_key(kind, media)
        return self.cache.get(kind, key, ext)

    def _schedule_derived(self, media: dict) -> None:
        project_id = self.require().document["id"]
        for kind in self._wanted(media):
            if self.derived_path(kind, media):
                continue
            key, _ = self._derived_key(kind, media)
            params = {
                "media_id": media["id"],
                "path": media["path"],
                "fingerprint": media["fingerprint"],
                "probe": media["probe"],
            }
            resources = {"disk_io": 1}
            if kind == "proxy":
                params["encoder"] = self._encoder_choice()
                params["height"] = self.hardware.tuning()["proxy_height"]
                resources = {"gpu": 1} if params["encoder"].endswith("_nvenc") else {"cpu_heavy": 1}
            name = Path(media["path"]).name
            label = {"thumbs": "Miniaturas", "waveform": "Forma de onda", "proxy": "Proxy de edición"}[kind]
            self.queue.submit(
                DERIVED[kind][0],
                params,
                project_id=project_id,
                resources=resources,
                cache_key=f"{kind}:{key}",
                label=f"{label}: {name}",
            )

    def _ensure_derived(self) -> None:
        """Al abrir: regenera derivados que falten (caché vaciada o trabajo interrumpido)."""
        for media in self.require().document["media"]:
            if Path(media["path"]).is_file():
                self._schedule_derived(media)

    def media_listing(self) -> list[dict]:
        with self.lock:
            project = self.require()
            jobs = self.queue.list(project.document["id"])
            out = []
            for m in project.document["media"]:
                derived_state = {}
                for kind in self._wanted(m):
                    if self.derived_path(kind, m):
                        derived_state[kind] = {"state": "ready"}
                        continue
                    job = next(
                        (j for j in jobs if j["type"] == DERIVED[kind][0] and j["params"].get("media_id") == m["id"]),
                        None,
                    )
                    if job is None:
                        derived_state[kind] = {"state": "missing"}
                    else:
                        state = {
                            "queued": "pending",
                            "running": "running",
                            "cancelling": "running",
                            "done": "ready",
                            "failed": "failed",
                            "cancelled": "cancelled",
                        }[job["status"]]
                        derived_state[kind] = {
                            "state": state,
                            "progress": job["progress"],
                            "error": job["error"],
                            "job_id": job["id"],
                        }
                online = Path(m["path"]).is_file()
                playable = online and (
                    not m["probe"]["needs_proxy"] or derived_state.get("proxy", {}).get("state") == "ready"
                )
                out.append({**m, "online": online, "playable": playable, "derived": derived_state})
            return out

    def retry_derived(self, media_id: str) -> None:
        with self.lock:
            self._schedule_derived(self.media(media_id))

    # ---- Edición ---------------------------------------------------------------------------------
    def animation_presets(self) -> list[dict]:
        """Presets de animación de entrada, salida y bucle incluidos (ADR-0018)."""
        return animations.load_presets(self.animations_dir)

    def _with_preset(self, edit: dict) -> dict:
        """`clip.animate` llega con el id del preset; el motor recibe el preset completo (el clip guarda una copia)."""
        if edit.get("op") != "clip.animate" or not isinstance(edit.get("preset"), str):
            return edit
        preset = next((p for p in self.animation_presets() if p["id"] == edit["preset"]), None)
        if preset is None:
            raise VeditError("animation.unknown_preset", "Esa animación no existe.", edit["preset"])
        return {**edit, "preset": preset}

    def edit(self, edit: dict) -> dict:
        """Aplica una operación de la línea de tiempo (pistas, clips, ajustes) como una operación reversible."""
        with self.lock:
            project = self.require()
            edit = self._with_preset(edit)
            result = apply_edit(project.document, edit)
            project.apply(edit["op"], result.label, result.patch)
            state = self._changed()
        return {**state, "info": result.info, "label": result.label}

    def edit_batch(self, edits: list[dict], label: str) -> dict:
        """Varias operaciones de la línea de tiempo como UNA sola operación deshacible."""
        with self.lock:
            project = self.require()
            result, _ = apply_steps(project.document, [edit_step(self._with_preset(e)) for e in edits], label)
            project.apply("batch", label, result.patch)
            state = self._changed()
        return {**state, "label": label}

    # ---- Comentarios -----------------------------------------------------------------------------
    def comments(self) -> list[dict]:
        with self.lock:
            return comments.listing(self.require().document)

    def comment_add(self, text: str, type_: str, time: int, duration: int = 0, attachment: dict | None = None) -> dict:
        with self.lock:
            project = self.require()
            result = comments.add_comment(
                project.document, project.version, text, type_, time, duration=duration, attachment=attachment
            )
            project.apply("comment.add", result.label, result.patch)
            self._changed()
            return {"comment_id": result.info["comment_id"], "comments": comments.listing(project.document)}

    def comment_add_on_media(self, text: str, type_: str, media_id: str, source_time: int) -> dict:
        """Nota sobre un instante del medio original (no hace falta que esté en la línea de tiempo)."""
        with self.lock:
            project = self.require()
            result = comments.add_comment_on_media(
                project.document, project.version, text, type_, media_id, source_time
            )
            project.apply("comment.add", result.label, result.patch)
            self._changed()
            return {"comment_id": result.info["comment_id"], "comments": comments.listing(project.document)}

    def comment_update(self, comment_id: str, **changes) -> dict:
        with self.lock:
            project = self.require()
            result = comments.update_comment(project.document, comment_id, **changes)
            project.apply("comment.update", result.label, result.patch)
            self._changed()
            return {"comments": comments.listing(project.document)}

    def comment_delete(self, comment_id: str) -> dict:
        with self.lock:
            project = self.require()
            result = comments.delete_comment(project.document, comment_id)
            project.apply("comment.delete", result.label, result.patch)
            self._changed()
            return {"comments": comments.listing(project.document)}

    # ---- Exportación -----------------------------------------------------------------------------
    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def export_profiles_dir(self) -> Path:
        """Perfiles de exportación del usuario («Guardar como perfil»); los de fábrica están en config y no se tocan."""
        return self.data_dir / "export-profiles"

    def export_profiles(self, config_dir: Path) -> list[dict]:
        return load_profiles(config_dir / "export-profiles", self.export_profiles_dir)

    def save_export_profile(
        self, config_dir: Path, profile_id: str, overrides: dict, name: str, description: str
    ) -> dict:
        """Guarda como perfil los ajustes efectivos (el perfil de partida más lo cambiado), validados como al exportar."""
        overrides = {k: v for k, v in overrides.items() if v is not None and k not in ("range", "folder")}
        base = get_profile(config_dir / "export-profiles", profile_id, self.export_profiles_dir)
        return save_user_profile(
            self.export_profiles_dir, name, ExportSettings.from_profile(base, **overrides), description
        )

    def delete_export_profile(self, profile_id: str) -> None:
        delete_user_profile(self.export_profiles_dir, profile_id)

    EXPORT_BATCH_MAX = 10

    def start_exports(self, config_dir: Path, items: list[tuple[str, dict, str | None]]) -> list[dict]:
        """Exportación por lotes: valida TODAS (como `start_export`) y solo entonces las encola. Los nombres repetidos
        no chocan: cada archivo recibe un nombre libre al terminar."""
        if not 1 <= len(items) <= self.EXPORT_BATCH_MAX:
            raise VeditError("export.batch_size", f"Un lote lleva entre 1 y {self.EXPORT_BATCH_MAX} exportaciones.")
        prepared = [self._prepare_export(config_dir, *item) for item in items]
        return [self._submit_export(*p) for p in prepared]

    def start_export(
        self, config_dir: Path, profile_id: str, overrides: dict, name: str | None, document: dict | None = None
    ) -> dict:
        """Valida (línea de tiempo no vacía, medios presentes, espacio) y encola la exportación.
        Con `document` se exporta ese documento (p. ej. la versión de revisión de un plan) en vez del proyecto abierto."""
        return self._submit_export(*self._prepare_export(config_dir, profile_id, overrides, name, document))

    def _prepare_export(
        self, config_dir: Path, profile_id: str, overrides: dict, name: str | None, document: dict | None = None
    ) -> tuple[dict, ExportSettings, str, dict]:
        """Valida y devuelve (documento, ajustes, nombre, destino). `overrides` puede llevar, además de los ajustes,
        `range` ({start, end} en flicks: solo ese tramo) y `folder` (carpeta de destino; por defecto, `exports`)."""
        with self.lock:
            project = self.require()
            document = document if document is not None else copy.deepcopy(project.document)
        profile = get_profile(config_dir / "export-profiles", profile_id, self.export_profiles_dir)
        overrides = {k: v for k, v in overrides.items() if v is not None}
        span, folder = overrides.pop("range", None), overrides.pop("folder", None)
        if "loudness_lufs" in overrides:
            self.memory.note_choice("audio.loudness_lufs", overrides["loudness_lufs"], profile.get("loudness_lufs"))
        elif (
            profile.get("loudness_lufs") is not None
            and (habitual := self.memory.value("audio.loudness_lufs")) is not None
        ):
            overrides["loudness_lufs"] = habitual
        settings = ExportSettings.from_profile(profile, **overrides)
        target = {"range": list(check_range(document, span["start"], span["end"])) if span else None,
                  "folder": str(self.export_folder(folder)) if folder else None}  # fmt: skip
        plan = self._export_plan(document, settings, target["range"])  # errores comprensibles antes de encolar
        if plan.scene_jobs:
            electron_command()  # los gráficos necesitan el renderizador de Electron compilado: se avisa antes de encolar
        check_space(plan, self._out_dir(target["folder"]))
        return document, settings, (name or "").strip() or project.document["name"], target

    def _submit_export(self, document: dict, settings: ExportSettings, label_name: str, target: dict) -> dict:
        return self.queue.submit(
            "render.export",
            {"document": document, "settings": settings.to_dict(), "name": label_name, **target},
            project_id=document["id"],
            resources=self._export_resources(settings, target.get("range")),
            label=f"Exportar: {label_name}",
        )

    SHORT_EXPORT_S = 120

    @classmethod
    def _export_resources(cls, settings: ExportSettings, span: list[int] | None = None) -> dict:
        """Un tramo corto por CPU pide la mitad del cupo: así no espera a que acabe otro trabajo pesado (p. ej.
        separar hablantes de un video largo), que es lo que hacía parecer que una vista previa no hacía nada."""
        if settings.encoder in HW_ENCODERS:
            return {"cpu_heavy": 1, "gpu": 1}
        short = span is not None and span[1] - span[0] <= cls.SHORT_EXPORT_S * FLICKS_PER_SECOND
        return {"cpu_heavy": 1} if short else {"cpu_heavy": 2}

    def _export_plan(self, document: dict, settings: ExportSettings, span: list[int] | None):
        if document.get("sequences"):  # clips compuestos: cada uno, con la ruta que tendrá su intermedio
            document, _ = plan_nested(document, settings, segment_cache(self.data_dir / "cache"))
        if span:
            return build_excerpt_plan(document, settings, span[0], span[1], fonts_dir=self.speech.fonts_dir)
        return build_plan(document, settings, fonts_dir=self.speech.fonts_dir)

    def _out_dir(self, folder: str | None) -> Path:
        return Path(folder) if folder else self._ensure(self.exports_dir)

    @staticmethod
    def export_folder(folder: str) -> Path:
        """Carpeta de destino elegida por el usuario: ruta completa, existente y en la que se pueda escribir (se prueba
        creando y borrando un archivo vacío)."""
        path = Path(folder)
        if not path.is_absolute():
            raise VeditError(
                "export.bad_folder", "La carpeta de destino debe ser una ruta completa (por ejemplo D:\\Vídeos)."
            )
        if not path.is_dir():
            raise VeditError("export.bad_folder", f"La carpeta de destino no existe: {path}")
        # Un solo intento con nombre aleatorio: en Windows, `tempfile.mkstemp` reintenta sin fin cuando la carpeta niega la
        # escritura (os.access no ve los permisos de la ACL), y colgaría el servicio.
        probe_file = path / f".vedit-{uuid.uuid4().hex}.tmp"
        try:
            os.close(os.open(probe_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            os.unlink(probe_file)
        except OSError as e:
            raise VeditError(
                "export.folder_readonly", f"No se puede escribir en la carpeta de destino: {path}", str(e)
            ) from e
        return path

    def estimate_export(self, config_dir: Path, profile_id: str, overrides: dict, samples: bool) -> dict:
        """Tamaño estimado. Si basta una cuenta (tasa de bits fija) se devuelve ya; si no, con `samples` se encola un
        trabajo que exporta unas muestras cortas y lo mide (sin `samples`, solo se indica que hace falta medir)."""
        document, settings, _name, target = self._prepare_export(config_dir, profile_id, overrides, None)
        plan = self._export_plan(document, settings, target["range"])
        quick = bitrate_estimate(plan)
        if quick is not None:
            return quick
        if not samples:
            return {"method": None, "duration_s": round(plan.duration_flicks / 705_600_000, 3)}
        start, end = target["range"] or (0, timeline_end(document))
        job = self.queue.submit(
            "render.estimate",
            {"document": document, "settings": settings.to_dict(), "range": [start, end]},
            project_id=document["id"],
            resources=self._export_resources(settings),
            label="Estimar el tamaño de la exportación",
        )
        return {"method": "samples", "job": job}

    def resolve_nested(
        self, document: dict, settings: ExportSettings, progress=lambda _f: None, on_process=lambda _p: None
    ) -> tuple[dict, dict | None]:
        """Renderiza (o reutiliza de la caché) los intermedios de los clips compuestos y devuelve el documento aplanado
        y el informe; sin clips compuestos, el documento tal cual y None."""
        if not document.get("sequences"):
            return document, None
        return render_nested(
            document, settings, segment_cache(self.data_dir / "cache"), self._ensure(self.temp_dir), progress,
            on_process, scene_cache=self._ensure(self.data_dir / "cache" / "scenes"), fonts_dir=self.speech.fonts_dir,
        )  # fmt: skip

    def _job_estimate(self, ctx: JobContext, params: dict) -> dict:
        start, end = params["range"]
        settings = ExportSettings.from_dict(params["settings"])
        document, nested = self.resolve_nested(
            params["document"], settings, lambda f: ctx.progress(0.3 * f), ctx.on_process
        )
        progress = (lambda f: ctx.progress(0.3 + 0.7 * f)) if nested and nested["nested_rendered"] else ctx.progress
        return sample_estimate(
            document, settings, start, end,
            self._ensure(self.temp_dir), progress, ctx.on_process, fonts_dir=self.speech.fonts_dir,
            scene_cache=self._ensure(self.data_dir / "cache" / "scenes"),
        )  # fmt: skip

    def add_chapter_bar(self) -> dict:
        """Añade sobre todo el montaje un gráfico con la barra de capítulos (desde los marcadores); se puede deshacer."""
        with self.lock:
            doc = self.require().document
            total = timeline_end(doc)
            chapters = chapters_from_markers(doc["timeline"].get("markers") or [], total)
            if len(chapters) < 2:
                raise VeditError("chapters.too_few", "Hacen falta al menos dos capítulos: añade marcadores (tecla M).")
            return self.edit({"op": "graphic.add", "scene": chapter_bar_scene(chapters, total), "start": 0,
                              "duration": total, "name": "Barra de capítulos"})  # fmt: skip

    def save_frame(self, time: int, burn_captions: bool = True) -> dict:
        """Guarda el fotograma del montaje en `time` como PNG en la carpeta de exportación (igual que se exportaría)."""
        with self.lock:
            doc = copy.deepcopy(self.require().document)
        seconds = f"{time / 705_600_000:.2f}".replace(".", ",")
        name = f"{doc['name']} - fotograma {seconds} s"
        s = doc["settings"]
        doc, _ = self.resolve_nested(doc, ExportSettings(s["width"], s["height"], None, "libx264", "high", "contain"))
        path = save_frame(
            doc, time, self._ensure(self.exports_dir), self._ensure(self.temp_dir), name, burn_captions=burn_captions,
            fonts_dir=self.speech.fonts_dir, scene_cache=self._ensure(self.data_dir / "cache" / "scenes"),
        )  # fmt: skip
        return {"path": str(path), "size_bytes": path.stat().st_size}

    @staticmethod
    def _ensure(path: Path) -> Path:
        path.mkdir(parents=True, exist_ok=True)
        return path

    def render_cache(self, clear: bool = False) -> dict:
        """Uso de la caché de segmentos de exportación; con `clear`, la vacía (los trozos se regeneran al exportar)."""
        cache = segment_cache(self.data_dir / "cache")
        if clear:
            cache.evict(max_bytes=0)
        files = [p for p in cache.root.rglob("*") if p.is_file()] if cache.root.is_dir() else []
        return {"files": len(files), "bytes": sum(p.stat().st_size for p in files), "quota_bytes": cache.quota_bytes}

    def exports(self) -> list[dict]:
        """Exportaciones terminadas del proyecto abierto (las que siguen existiendo en disco)."""
        project_id = self.require().document["id"]
        out = []
        for job in self.queue.list(project_id, limit=200):
            if job["type"] == "render.export" and job["status"] == "done" and job.get("result"):
                path = Path(job["result"]["path"])
                if path.is_file():
                    out.append({"job_id": job["id"], "finished_at": job["finished_at"], **job["result"]})
        return out

    def export_file(self, job_id: str) -> Path:
        """Ruta del archivo exportado por un trabajo; solo sirve archivos dentro de la carpeta de destino de ese trabajo."""
        job = self.queue.get(job_id)
        if not job or job["type"] != "render.export" or job["status"] != "done":
            raise VeditError("export.unknown", "Esa exportación no existe.")
        path = Path(job["result"]["path"]).resolve()
        folder = Path(job["params"].get("folder") or self.exports_dir).resolve()
        if path.parent != folder or not path.is_file():
            raise VeditError("export.missing", "El archivo exportado ya no está en la carpeta de destino.")
        return path

    def _job_export(self, ctx: JobContext, params: dict) -> dict:
        """Exporta. Si la GPU (NVENC, Quick Sync o AMF) falla al codificar, se repite una vez con el codificador por CPU del mismo códec
        y el informe lo dice (`fallback`); si se canceló, o el fallo no es de FFmpeg, no se repite."""
        settings = ExportSettings.from_dict(params["settings"])
        fallback = None
        try:
            report = self._export_once(ctx, params, settings)
        except VeditError as exc:
            cpu = CPU_FALLBACK.get(settings.encoder)
            if cpu is None or exc.code != "ffmpeg.failed" or ctx.cancel_event.is_set():
                raise
            fallback = {"from": settings.encoder, "to": cpu, "reason": exc.detail or exc.user_message}
            ctx.progress(0.0, "La GPU no pudo codificar: se repite por CPU…")
            settings = replace(settings, encoder=cpu)
            try:
                report = self._export_once(ctx, params, settings)
            except VeditError as again:
                raise VeditError(
                    again.code,
                    f"{again.user_message} Antes falló la GPU y se intentó por CPU.",
                    again.detail,
                ) from again
        report["settings"] = settings.to_dict()
        report["range"] = params.get("range")
        report["fallback"] = fallback
        return report

    def _export_once(self, ctx: JobContext, params: dict, settings: ExportSettings) -> dict:
        out_dir = self._out_dir(params.get("folder"))
        # Clips compuestos: primero sus intermedios (el primer 30 % de la barra si hay que renderizar alguno).
        document, nested = self.resolve_nested(
            params["document"], settings, lambda f: ctx.progress(0.3 * f, "Renderizando los clips compuestos…"),
            ctx.on_process,
        )  # fmt: skip
        progress = (lambda f: ctx.progress(0.3 + 0.7 * f)) if nested and nested["nested_rendered"] else ctx.progress
        # Un tramo se exporta de una vez: los segmentos y su caché son del montaje entero.
        segments = None if params.get("range") else should_segment(document, settings)
        if segments:  # montaje largo con cortes seguros: por trozos, reutilizando los que no cambiaron
            report = run_segmented_export(
                document,
                settings,
                segments,
                out_dir,
                self._ensure(self.temp_dir),
                params["name"],
                segment_cache(self.data_dir / "cache"),
                progress,
                ctx.on_process,
                scene_cache=self._ensure(self.data_dir / "cache" / "scenes"),
                fonts_dir=self.speech.fonts_dir,
            )
        else:
            plan = self._export_plan(document, settings, params.get("range"))
            report = run_export(
                plan,
                out_dir,
                self._ensure(self.temp_dir),
                params["name"],
                progress,
                ctx.on_process,
                scene_cache=self._ensure(self.data_dir / "cache" / "scenes"),
            )
        if nested:
            report["nested"] = nested
        return report

    # ---- Vista previa renderizada (Fase 11) -------------------------------------------------------
    # Un tramo del montaje exportado a 540p con el mismo plan que la exportación: se ve y se oye todo lo que el visor no
    # muestra (mosaico de caras, efectos de voz, filtros de audio…). El archivo se identifica por el contenido del proyecto
    # y el tramo: si no cambió nada, se reutiliza. Se guardan los últimos PREVIEW_KEEP.
    PREVIEW_HEIGHT = 540
    PREVIEW_KEEP = 10

    def _preview_dir(self) -> Path:
        return self._ensure(self.data_dir / "cache" / "preview")

    def start_preview_render(self, start: int, end: int, encoder: str, check_only: bool = False) -> dict:
        """Encola el render del tramo (o lo reutiliza). Con `check_only` solo dice qué archivo le corresponde al montaje
        de ahora y si ya existe: así la interfaz sabe si lo que muestra sigue al día."""
        with self.lock:
            document = copy.deepcopy(self.require().document)
        span = list(check_range(document, start, end))
        s = document["settings"]
        h = min(self.PREVIEW_HEIGHT, s["height"]) // 2 * 2
        w = max(2, round(s["width"] * h / s["height"] / 2) * 2)
        settings = ExportSettings(
            width=w, height=h, fps=None, encoder=encoder, quality="low", fit="contain", segments="off"
        )
        key = hashlib.sha256(
            json.dumps([document, span, settings.to_dict()], sort_keys=True, default=str).encode()
        ).hexdigest()[:24]
        if check_only or (self._preview_dir() / f"{key}.mp4").is_file():
            return {"key": key, "cached": (self._preview_dir() / f"{key}.mp4").is_file(), "job_id": None, "range": span}
        plan = self._export_plan(document, settings, span)  # errores comprensibles antes de encolar
        check_space(plan, self._preview_dir())
        job = self.queue.submit(
            "render.preview",
            {
                "document": document,
                "settings": settings.to_dict(),
                "name": key,
                "range": span,
                "folder": str(self._preview_dir()),
            },
            project_id=document["id"],
            resources=self._export_resources(settings),
            label="Renderizar la vista previa",
        )
        return {"key": key, "cached": False, "job_id": job["id"], "range": span}

    def _job_preview(self, ctx: JobContext, params: dict) -> dict:
        report = self._job_export(ctx, params)
        files = sorted(self._preview_dir().glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[self.PREVIEW_KEEP :]:
            try:
                old.unlink()
            except OSError:
                pass  # en uso por el visor: se borrará la próxima vez
        return {**report, "key": params["name"]}

    def preview_file(self, key: str) -> Path:
        path = self._preview_dir() / f"{key}.mp4"
        if not re.fullmatch(r"[0-9a-f]{24}", key) or not path.is_file():
            raise VeditError("preview.unknown", "Esa vista previa ya no existe: vuelve a renderizarla.")
        return path

    # ---- Trabajos ------------------------------------------------------------------------------
    def _check_source(self, params: dict) -> Path:
        path = Path(params["path"])
        if not path.is_file():
            raise VeditError("media.offline", f"No se encuentra el archivo original: {path.name}", str(path))
        if fingerprint(path) != params["fingerprint"]:
            raise VeditError("media.changed", f"El archivo «{path.name}» cambió desde que se importó.")
        return path

    # ---- Reintentar tareas (etapa 1 del plan A–H) ---------------------------------------------------------------
    def retry_job(self, job_id: str) -> dict:
        """Reintenta una tarea fallida o cancelada del proyecto abierto (ver `JobQueue.retry`)."""

        def same_project(job: dict) -> None:
            pid = job.get("project_id")
            if pid is None:
                return
            with self.lock:
                open_id = self.project.document["id"] if self.project else None
            if open_id != pid:
                raise VeditError("job.other_project", "Esa tarea es de otro proyecto: ábrelo para reintentarla.")

        return self.queue.retry(job_id, guard=same_project)

    def check_media_unchanged(self, media: dict) -> None:
        """Antes de reintentar: el archivo del medio sigue en su sitio y es el mismo que se importó (huella)."""
        if not media.get("path"):
            return
        if not media.get("fingerprint"):
            if not Path(media["path"]).is_file():
                raise VeditError("media.offline", f"No se encuentra el archivo: {Path(media['path']).name}", media["path"])
            return
        self._check_source({"path": media["path"], "fingerprint": media["fingerprint"]})

    def check_clip_media_unchanged(self, clip_id: str) -> None:
        with self.lock:
            doc = self.require().document
            clip = next((c for t in doc["timeline"]["tracks"] for c in t["clips"] if c["id"] == clip_id), None)
            if clip is None:
                raise VeditError("job.retry_stale", "Ese clip ya no está en la línea de tiempo: vuelve a lanzarlo.")
            media = next((m for m in doc["media"] if m["id"] == clip.get("media_id")), None)
        if media is None:
            raise VeditError("media.unknown", "El medio de ese clip ya no está en el proyecto.")
        self.check_media_unchanged(media)

    def _retry_export(self, job: dict) -> dict:
        """Reexporta la MISMA instantánea del montaje que se pidió (la línea de tiempo y los ajustes se guardaron
        enteros en el trabajo). Antes se comprueba lo que la instantánea no contiene: que cada archivo de medio usado
        siga ahí y sea el mismo (huella), que el plan se pueda construir (fuentes, LUT y plugins tal como estén ahora),
        la carpeta de destino y el espacio libre. El archivo de salida nunca sobrescribe otro (`unique_path`)."""
        p = job["params"]
        document = p["document"]
        settings = ExportSettings.from_dict(p["settings"])
        used: set[str] = set()
        for tracks in [document["timeline"]["tracks"], *(s["tracks"] for s in document.get("sequences") or [])]:
            for track in tracks:
                for clip in track["clips"]:
                    used.update(x for x in (clip.get("media_id"), (clip.get("params") or {}).get("audio_from")) if x)
        for media in document.get("media") or []:
            if media["id"] in used:
                self.check_media_unchanged(media)
        folder = str(self.export_folder(p["folder"])) if p.get("folder") else None
        plan = self._export_plan(document, settings, p.get("range"))
        if plan.scene_jobs:
            electron_command()
        check_space(plan, self._out_dir(folder))
        return self._submit_export(document, settings, p["name"], {"range": p.get("range"), "folder": folder})

    def _job_thumbs(self, ctx: JobContext, params: dict) -> dict:
        src = self._check_source(params)
        out, meta, cached = derived.thumbnails(
            src, params["probe"], params["fingerprint"], self.cache, self.temp_dir, ctx.progress, ctx.on_process
        )
        return {"path": str(out), "meta": meta, "cached": cached}

    def _job_waveform(self, ctx: JobContext, params: dict) -> dict:
        src = self._check_source(params)
        out, cached = derived.waveform(
            src, params["probe"], params["fingerprint"], self.cache, self.temp_dir, ctx.progress, ctx.on_process
        )
        return {"path": str(out), "cached": cached}

    def _job_proxy(self, ctx: JobContext, params: dict) -> dict:
        src = self._check_source(params)
        out, cached = derived.proxy(
            src,
            params["probe"],
            params["fingerprint"],
            self.cache,
            self.temp_dir,
            params["encoder"],
            ctx.progress,
            ctx.on_process,
            height=params.get("height", derived.PROXY_HEIGHT),
        )
        self.cache.evict(protect={out})
        return {"path": str(out), "cached": cached}

    # ---- Caché y presupuesto de VRAM (Fase 16) --------------------------------------------------
    def _protected_cache_paths(self) -> set[Path]:
        """Archivos de la caché usados por el proyecto actualmente abierto (no se borran al limpiar)."""
        protected: set[Path] = set()
        with self.lock:
            if not self.project:
                return protected
            media_list = list(self.project.document.get("media") or [])
        for m in media_list:
            p = Path(m.get("path", ""))
            if p.is_file():
                protected.add(p.resolve())
            for kind in DERIVED:
                try:
                    dp = self.derived_path(kind, m)
                    if dp and dp.is_file():
                        protected.add(dp.resolve())
                except Exception:
                    pass
        return protected

    @staticmethod
    def _folder_stats(folder: Path) -> dict[str, int]:
        if not folder.is_dir():
            return {"bytes": 0, "files": 0}
        total_b = 0
        total_f = 0
        for p in folder.rglob("*"):
            if p.is_file():
                total_b += p.stat().st_size
                total_f += 1
        return {"bytes": total_b, "files": total_f}

    def cache_status(self) -> dict:
        """Uso actual de todas las carpetas de caché (`media`, `segments`, `preview`, `scenes`)."""
        media_stats = self.cache.stats()
        seg_stats = self._folder_stats(self.data_dir / "cache" / "segments")
        prev_stats = self._folder_stats(self.data_dir / "cache" / "preview")
        scene_stats = self._folder_stats(self.data_dir / "cache" / "scenes")
        total_bytes = media_stats["total_bytes"] + seg_stats["bytes"] + prev_stats["bytes"] + scene_stats["bytes"]
        total_files = media_stats["files"] + seg_stats["files"] + prev_stats["files"] + scene_stats["files"]
        return {
            "total_bytes": total_bytes,
            "quota_bytes": self.cache.quota_bytes,
            "total_files": total_files,
            "buckets": {
                "media": {
                    "bytes": media_stats["total_bytes"],
                    "files": media_stats["files"],
                    "by_kind": media_stats["by_kind"],
                },
                "segments": seg_stats,
                "preview": prev_stats,
                "scenes": scene_stats,
            },
        }

    def evict_cache(
        self,
        max_bytes: int = 0,
        bucket: str | None = None,
        keep_open_project: bool = True,
    ) -> dict:
        """Libera espacio en la caché respetando los derivados del proyecto abierto si `keep_open_project` es True.
        No se hace mientras haya trabajos en marcha: una exportación, un render o un derivado pueden estar usando esos
        archivos (un render de vista previa o una exportación por segmentos fallarían a mitad)."""
        busy = [j for j in self.queue.list() if j["status"] in ("queued", "running", "cancelling")]
        if busy:
            raise VeditError(
                "cache.busy",
                f"Hay {len(busy)} tarea{'s' if len(busy) > 1 else ''} en marcha que puede{'n' if len(busy) > 1 else ''} estar "
                "usando la caché: espera a que termine o cancélala y vuelve a limpiar.",
            )
        before = self.cache_status()["total_bytes"]
        protected = self._protected_cache_paths() if keep_open_project else set()
        removed_count = 0
        if bucket in (None, "media"):
            removed = self.cache.evict(max_bytes=max_bytes, protect=protected)
            removed_count += len(removed)
        for name in ("segments", "preview", "scenes"):
            if bucket not in (None, name):
                continue
            folder = self.data_dir / "cache" / name
            if not folder.is_dir():
                continue
            files = [p for p in folder.rglob("*") if p.is_file() and p.resolve() not in protected]
            total = sum(p.stat().st_size for p in files)
            for p in sorted(files, key=lambda f: f.stat().st_mtime):
                if total <= max(0, max_bytes):
                    break
                sz = p.stat().st_size
                try:
                    p.unlink()
                    total -= sz
                    removed_count += 1
                except OSError:
                    continue
        after_status = self.cache_status()
        return {
            "removed_files": removed_count,
            "freed_bytes": max(0, before - after_status["total_bytes"]),
            "status": after_status,
        }

    def vram_report(self, gpus: list[dict] | None = None) -> dict:
        """Evalúa el presupuesto de VRAM frente a cada modelo del catálogo."""
        gpu_list = system.nvidia_gpus() if gpus is None else gpus
        models_out = []
        for m in self.speech.models.list():
            req = int(m.get("est_vram_mb") or 0)
            budget = system.check_vram_budget(req, gpus=gpu_list)
            models_out.append(
                {
                    "id": m["id"],
                    "name": m["name"],
                    "kind": m["kind"],
                    "est_vram_mb": req,
                    "installed": m["status"]["state"] == "installed",
                    **budget,
                }
            )
        return {
            "margin_mb": system.VRAM_MARGIN_MB,
            "gpus": gpu_list,
            "models": models_out,
        }
