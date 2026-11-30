"""Composición de la aplicación: registra capacidades de cada capa y expone la API."""

from __future__ import annotations

import json
import logging
import mimetypes
import platform
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Body, FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import vedit_ai.capabilities
import vedit_engine.capabilities
from vedit_ai.llm.translate import LANGUAGES as TRANSLATE_LANGUAGES
from vedit_core import CORE_API_VERSION
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_core.schemas import validate
from vedit_engine import system
from vedit_engine.audio.filters import VOICE_FX
from vedit_engine.render import CONTAINERS, ENCODER_LABELS, ENCODERS
from vedit_engine.render.profiles import ALPHA_CODECS, HW_ENCODERS, INTERMEDIATES

from . import shortcuts as shortcuts_store
from .diagnostics import FailureLog, build_bundle, failures_from_job, run_selftest
from .events import EventHub
from .resource_monitor import ResourceMonitor
from .settings import DEV_ORIGINS, Settings
from .workspace import Workspace

log = logging.getLogger(__name__)
TOKEN_HEADER = "X-Vedit-Token"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}

# Código HTTP por familia de error; el resto, 400.
ERROR_STATUS = {
    "project.none": 409,
    "media.unknown": 404,
    "preview.unknown": 404,
    "cache.busy": 409,
    "media.not_ready": 409,
    "auth.invalid_token": 401,
    "export.unknown": 404,
    "export.missing": 404,
    "projects.unknown": 404,
    "projects.no_thumb": 404,
    "plugins.no_card": 404,
}


class ProjectFps(BaseModel):
    num: int
    den: int


class InitialSettings(BaseModel):
    width: int | None = None
    height: int | None = None
    fps: ProjectFps | None = None


class CreateProject(BaseModel):
    name: str
    settings: InitialSettings | None = None


class OpenProject(BaseModel):
    path: str


class CaptionRef(BaseModel):
    set_id: str
    segment_id: str


class VoiceFromCaptionsBody(BaseModel):
    name: str
    segments: list[CaptionRef]


class VoiceSaveBody(BaseModel):
    speaker: int


class HardwareBody(BaseModel):
    profile: str


class HardwareLimitsBody(BaseModel):
    """Solo se cambian las claves enviadas; null vuelve al valor automático del perfil (etapa 13)."""

    heavy_jobs: int | None = None
    gpu_for_ai: bool | None = None
    ai_threads: int | None = None
    min_free_ram_mb: int | None = None


class AutosaveBody(BaseModel):
    enabled: bool | None = None
    minutes: int | None = None


class ImportMedia(BaseModel):
    paths: list[str]


class CommentBody(BaseModel):
    text: str = ""
    type: str = "general"
    time: int
    duration: int = 0
    # Imagen ya importada al proyecto o sticker incluido (etapa 11): {kind: image, media_id} | {kind: sticker, template}
    attachment: dict | None = None


class MediaCommentBody(BaseModel):
    text: str
    type: str = "general"
    media_id: str
    source_time: int


class CommentPatch(BaseModel):
    status: str | None = None
    result: str | None = None
    text: str | None = None
    type: str | None = None
    time: int | None = None
    duration: int | None = None
    source_time: int | None = None  # mover una nota a otro instante del medio original (flicks)
    attachment: dict | None = None  # cambiar el adjunto (null lo quita)


class ModelDownload(BaseModel):
    accept_license: bool = False
    accept_bytes: int = 0


class ModelActive(BaseModel):
    model_id: str


class TranscribeBody(BaseModel):
    media_id: str
    profile: str | None = None
    language: str | None = None
    model_id: str | None = None
    auto_adjust: bool = True
    device: str = "auto"


class ReprocessBody(BaseModel):
    segment_ids: list[str]
    model_id: str | None = None
    profile: str | None = None
    language: str | None = None
    device: str = "auto"


class StyleBody(BaseModel):
    style: dict
    replace: bool = False


class StylePreviewBody(BaseModel):
    style: dict
    text: str = ""


class SaveStyleBody(BaseModel):
    name: str
    style: dict
    id: str | None = None
    description: str = ""


class TranscriptPick(BaseModel):
    cue_id: str
    word_id: str


class TranscriptCut(BaseModel):
    words: list[TranscriptPick]
    ripple: bool = True


class CaptionExport(BaseModel):
    format: str
    name: str | None = None


class ExportRange(BaseModel):
    start: int  # flicks del montaje
    end: int


class ExportFps(BaseModel):
    num: int
    den: int = 1


class ExportBody(BaseModel):
    profile_id: str
    # Resolución y fps propios (si no, los del perfil); tramo del montaje y carpeta de destino (si no, todo y `exports`).
    width: int | None = None
    height: int | None = None
    fps: ExportFps | None = None
    range: ExportRange | None = None
    folder: str | None = None
    # Audio (frecuencia 44 100 o 48 000, 1 o 2 canales, kb/s) y transparencia (ProRes 4444 o VP9).
    audio_rate: int | None = None
    audio_channels: int | None = None
    audio_bitrate_kbps: int | None = None
    alpha: bool | None = None
    subtitles: str | None = None
    sidecars: list[str] | None = None
    encoder: str | None = None
    quality: str | None = None
    fit: str | None = None
    bitrate_kbps: int | None = None
    loudness_lufs: float | None = None
    true_peak_db: float | None = None
    segments: str | None = None
    container: str | None = None
    chapters: bool | None = None
    name: str | None = None


class ExportBatchBody(BaseModel):
    items: list[ExportBody]


class EstimateBody(ExportBody):
    samples: bool = False  # True: si hace falta, encola un trabajo que mide unas muestras


class SaveProfileBody(ExportBody):
    """«Guardar como perfil»: el perfil de partida y lo cambiado, con el nombre del perfil nuevo."""

    profile_name: str
    description: str = ""


class RelinkBody(BaseModel):
    path: str
    allow_different: bool = False


class RelocateBody(BaseModel):
    folder: str


class TranslateBody(BaseModel):
    target: str  # en, es, fr, pt, it, de


class TranslateExportBody(BaseModel):
    format: str = "srt"


class ProofreadApplyBody(BaseModel):
    items: list[dict]


class AutoColorBody(BaseModel):
    clip_ids: list[str]
    strength: float = 0.8


class MatchColorBody(BaseModel):
    clip_ids: list[str]
    reference_id: str
    strength: float = 1.0


class ExportLutBody(BaseModel):
    clip_id: str
    name: str | None = None


class FrameBody(BaseModel):
    time: int
    captions: bool = True


class StabilizeBody(BaseModel):
    smoothing: int = 15


class ScenesBody(BaseModel):
    threshold: float = 10.0


class AnalyzeBody(BaseModel):
    media_id: str
    options: dict = {}
    insights: bool = False


class PlanStatusBody(BaseModel):
    statuses: dict[str, str]


class PlanApplyBody(BaseModel):
    op_ids: list[str] | None = None
    ripple: bool = True


class PlanReviewBody(BaseModel):
    op_ids: list[str] | None = None
    profile: str = "review-540p"


class DenoiseBody(BaseModel):
    clip_ids: list[str]
    amount_db: float = 12.0


class DenoiseModelBody(BaseModel):
    clip_ids: list[str]
    strength_db: int = 100


class ClipIdsBody(BaseModel):
    clip_ids: list[str]


class AbBody(BaseModel):
    clip_id: str
    start_s: float = 0.0
    duration_s: float = 8.0


class PreviewRenderBody(BaseModel):
    start: int
    end: int
    check_only: bool = False


class ShortcutsBody(BaseModel):
    overrides: dict[str, list[str]]


class MulticamBody(BaseModel):
    clip_id: str
    media_ids: list[str]


class SyncAudioBody(BaseModel):
    clip_id: str
    media_id: str
    mute_camera: bool = True


class BeatsBody(BaseModel):
    clip_id: str
    every: int = 1


class DuckBody(BaseModel):
    music_clip_ids: list[str] | None = None
    voice_clip_ids: list[str] | None = None
    duck_db: float | None = None
    attack_s: float | None = None
    release_s: float | None = None
    hold_s: float | None = None


class SuggestGraphicsBody(BaseModel):
    use_llm: bool = True


class AcceptGraphicBody(BaseModel):
    start: int | None = None
    duration: int | None = None


class ColorBody(BaseModel):
    color: dict


class SavePresetBody(BaseModel):
    name: str
    color: dict
    description: str = ""
    id: str | None = None


class WhiteBalanceBody(BaseModel):
    clip_id: str
    time: int | None = None
    point: dict | None = None
    radius: float = 0.02


class InterpretBody(BaseModel):
    comment_ids: list[str] | None = None
    use_llm: bool = True


class ProposalIdsBody(BaseModel):
    proposal_ids: list[str]
    confirmed: list[str] = []
    profile: str = "review-540p"


class ReviseBody(BaseModel):
    intent: str | None = None
    params: dict = {}


class ProfileApplyBody(BaseModel):
    profile_id: str
    canvas: bool = True
    captions: bool = True


class ProfileUpdateBody(BaseModel):
    section: str
    values: dict


class ProfileSaveBody(BaseModel):
    profile: dict


class ProfileFromProjectBody(BaseModel):
    name: str


class RuleBody(BaseModel):
    scope: str = "global"
    scope_key: str | None = None
    status: str = "active"
    kind: str = "instruction"
    title: str = ""
    text: str = ""
    key: str | None = None
    value: object = None


class RulePatch(BaseModel):
    title: str | None = None
    text: str | None = None
    value: object = None
    status: str | None = None
    scope: str | None = None
    scope_key: str | None = None


class RuleStatusBody(BaseModel):
    status: str
    scope: str | None = None
    scope_key: str | None = None


class CorrectionBody(BaseModel):
    kind: str
    key: str
    value: object = None
    context: dict = {}


class ExperimentsBody(BaseModel):
    enabled: bool


class TrackBody(BaseModel):
    clip_id: str
    box: dict
    time: int
    algorithm: str = "csrt"


class TrackApplyBody(BaseModel):
    mode: str
    target_id: str | None = None
    smooth: int = 5
    zoom: float = 1.6
    offset_x: float = 0.0
    offset_y: float = 0.0


class FailureBody(BaseModel):
    source: str = "ui"
    message: str
    code: str | None = None
    detail: str | None = None
    stack: str | None = None
    context: dict | None = None
    level: str = "error"


class SectionBody(BaseModel):
    start: int
    end: int
    name: str | None = None


class SectionPatch(BaseModel):
    name: str | None = None
    start: int | None = None
    end: int | None = None


class SectionSplitBody(BaseModel):
    every_s: float


class SectionsToTimelineBody(BaseModel):
    section_ids: list[str]
    gap_s: float = 0.0


class HighlightRange(BaseModel):
    start: int  # flicks del medio original
    end: int


class HighlightsBody(BaseModel):
    media_id: str
    top: int = 10
    use_llm: bool = False
    length_s: float | None = None  # sin ella, la duración por defecto guardada
    ranges: list[HighlightRange] | None = None  # sin tramos, el medio entero


class HighlightsSaveBody(BaseModel):
    indexes: list[int] | None = None
    ids: list[str] | None = None


class HighlightsSettingsBody(BaseModel):
    default_length_s: float


class HighlightItemBody(BaseModel):
    length_s: float | None = None
    start: int | None = None
    end: int | None = None
    name: str | None = None


class HighlightSearchBody(BaseModel):
    order: list[str] | None = None
    length_s: float | None = None


class DiarizeBody(BaseModel):
    media_id: str
    num_speakers: int | None = None
    threshold: float = 0.8


class SpeakerRenameBody(BaseModel):
    speaker: int
    label: str


class MediaIdBody(BaseModel):
    media_id: str


class FacesBody(BaseModel):
    clip_id: str


class MosaicBody(BaseModel):
    people: list[int] | None = None  # None = todas las personas del análisis


class ReframeBody(BaseModel):
    person: int = 0
    smooth_s: float = 1.0
    zoom: float | None = None


class VersionSaveBody(BaseModel):
    name: str | None = None
    note: str | None = None


class VersionGenerateBody(BaseModel):
    kind: str = "short"
    target_s: float | None = None
    use_llm: bool = True


class VersionRenameBody(BaseModel):
    name: str


class VersionExportBody(BaseModel):
    profile_id: str = "review-540p"
    name: str | None = None
    overrides: dict = {}


class CacheEvictBody(BaseModel):
    max_bytes: int = 0
    bucket: str | None = None
    keep_open_project: bool = True


class CapabilityCache:
    """La detección prueba encoders reales (unos segundos): se hace una vez y se refresca a petición."""

    def __init__(self, registry: CapabilityRegistry):
        self._registry = registry
        self._report: dict | None = None
        self._lock = threading.Lock()

    def get(self, refresh: bool = False) -> dict:
        with self._lock:
            if self._report is None or refresh:
                report = self._registry.report()
                validate("capability", report)
                self._report = report
            return self._report


def build_registry() -> CapabilityRegistry:
    registry = CapabilityRegistry()
    vedit_engine.capabilities.register(registry)
    vedit_ai.capabilities.register(registry)
    return registry


def create_app(settings: Settings | None = None, registry: CapabilityRegistry | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    paths = settings.paths
    capabilities = CapabilityCache(registry or build_registry())
    events = EventHub()

    def encoder_choice() -> str:
        """NVENC si la detección real lo confirmó; si no, libx264 en CPU."""
        caps = {c["id"]: c["status"] for c in capabilities.get()["capabilities"]}
        return "h264_nvenc" if caps.get("encoder.h264_nvenc") == "available" else "libx264"

    workspace = Workspace(settings.data_root, events, encoder_choice, models_dir=settings.models_dir)
    speech = workspace.speech
    usage_monitor = ResourceMonitor(Path(settings.data_root))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        workspace.autosave.start()
        workspace.hardware.start()
        yield
        usage_monitor.stop()
        workspace.shutdown()

    app = FastAPI(title="Editor de video IA — servicio local", version="0.1.0", lifespan=lifespan)
    app.state.workspace = workspace
    app.add_middleware(
        CORSMiddleware,
        allow_origins=DEV_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        if settings.token and request.url.path.startswith("/api/") and request.method != "OPTIONS":
            supplied = request.headers.get(TOKEN_HEADER) or request.query_params.get("token", "")
            if not secrets.compare_digest(supplied, settings.token):
                return JSONResponse({"code": "auth.invalid_token", "user_message": "Token no válido."}, 401)
        return await call_next(request)

    version_file = paths.root / "VERSION"
    app_version = version_file.read_text(encoding="utf-8").strip() if version_file.is_file() else "desarrollo"

    def failure_context() -> dict:
        ctx: dict = {"core_api": CORE_API_VERSION, "app_version": app_version, "python": platform.python_version()}
        project = workspace.project
        if project is not None:
            ctx["project"] = {
                "id": project.document["id"],
                "name": project.document["name"],
                "version": project.version,
            }
        return ctx

    failures = FailureLog(settings.data_root / "logs", failure_context)
    app.state.failures = failures
    workspace.queue.on_failure = failures_from_job(failures)

    @app.exception_handler(VeditError)
    async def vedit_error(request: Request, exc: VeditError):
        status = ERROR_STATUS.get(exc.code, 400)
        entry = failures.record(
            "backend", exc.user_message, code=exc.code, detail=exc.detail,
            context={"route": f"{request.method} {request.url.path}", "status": status},
            level="error" if status >= 500 else "warning",
        )  # fmt: skip
        body = exc.to_dict()
        if entry:
            body["failure_id"] = entry["id"]
        return JSONResponse(body, status_code=status)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        entry = failures.record_exception(
            "backend", exc, code="server.crashed", context={"route": f"{request.method} {request.url.path}"}
        )
        return JSONResponse(
            {
                "code": "server.crashed",
                "user_message": "El servicio tuvo un error inesperado; quedó registrado.",
                "detail": f"{type(exc).__name__}: {exc}",
                "failure_id": entry["id"] if entry else None,
            },
            status_code=500,
        )

    # ---- Diagnóstico y registro de fallos ------------------------------------------------------
    @app.post("/api/diagnostics/failure")
    def diagnostics_failure(body: FailureBody):
        entry = failures.record(
            body.source,
            body.message,
            code=body.code,
            detail=body.detail,
            stack=body.stack,
            context=body.context,
            level=body.level,
        )
        return {"id": entry["id"] if entry else None, "recorded": entry is not None}

    @app.get("/api/diagnostics/failures")
    def diagnostics_failures(limit: int = 100, level: str | None = None):
        return {"failures": failures.recent(max(1, min(limit, 500)), level), "file": str(failures.path)}

    @app.delete("/api/diagnostics/failures")
    def diagnostics_clear():
        return {"cleared_files": failures.clear()}

    @app.delete("/api/diagnostics/failures/{failure_id}")
    def diagnostics_remove(failure_id: str):
        """Quita una sola entrada (la autoprueba quita así la suya y no vacía el registro del usuario)."""
        return {"removed": failures.remove(failure_id)}

    @app.post("/api/diagnostics/selftest")
    def diagnostics_selftest():
        return run_selftest(workspace, capabilities.get(), settings.data_root, failures)

    @app.post("/api/diagnostics/bundle")
    def diagnostics_bundle():
        test = run_selftest(workspace, capabilities.get(), settings.data_root, failures)
        out = build_bundle(
            workspace, failures, test, system.system_info(), capabilities.get(), settings.data_root / "logs"
        )
        return {"path": str(out), "size_bytes": out.stat().st_size, "status": test["status"]}

    @app.get("/api/health")
    def health():
        return {"status": "ok", "core_api": CORE_API_VERSION, "root": str(paths.root)}

    @app.get("/api/system")
    def system_info():
        return system.system_info()

    @app.get("/api/hardware")
    def hardware_status():
        """Equipo detectado, perfil (automático o elegido) y lo que ajusta (ADR-0017)."""
        return workspace.hardware.status()

    @app.put("/api/hardware")
    def hardware_choose(body: HardwareBody):
        return workspace.hardware.set_choice(body.profile)

    @app.put("/api/hardware/limits")
    def hardware_limits(body: HardwareLimitsBody):
        """Límites de recursos del usuario encima del perfil: trabajos pesados a la vez, GPU para la IA, hilos de CPU
        para la IA y RAM libre mínima para arrancar otro trabajo pesado."""
        return workspace.hardware.set_limits(body.model_dump(exclude_unset=True))

    @app.get("/api/system/cache")
    def system_cache():
        return workspace.cache_status()

    @app.post("/api/system/cache/evict")
    def system_cache_evict(body: CacheEvictBody | None = None):
        req = body or CacheEvictBody()
        return workspace.evict_cache(
            max_bytes=req.max_bytes,
            bucket=req.bucket,
            keep_open_project=req.keep_open_project,
        )

    @app.get("/api/system/usage")
    def system_usage():
        """Uso actual de CPU, RAM, VRAM y disco para el indicador de la interfaz (muestra en caché, sin esperar)."""
        return usage_monitor.snapshot()

    @app.get("/api/system/vram")
    def system_vram():
        return workspace.vram_report()

    @app.get("/api/capabilities")
    def get_capabilities(refresh: bool = False):
        return capabilities.get(refresh)

    @app.get("/api/modules")
    def get_modules():
        data = json.loads((paths.config / "modules.json").read_text(encoding="utf-8"))
        validate("modules", data)
        return data

    @app.get("/api/animations/presets")
    def animation_presets():
        """Presets de animación de entrada, salida y bucle (ADR-0018)."""
        return {"presets": workspace.animation_presets()}

    @app.get("/api/plugins")
    def get_plugins():
        report = capabilities.get()
        available = {
            p
            for c in report["capabilities"]
            if c["status"] in ("available", "degraded")
            for p in [c["id"], *c["provides"]]
        }
        return {"plugins": workspace.graphics.listing(available)}

    @app.get("/api/plugins/{plugin_id}/card")
    def plugin_card(plugin_id: str):
        """Imagen animada (WebP) de la tarjeta del plugin en la biblioteca de recursos."""
        return FileResponse(workspace.graphics.card(plugin_id), media_type="image/webp", headers={"Cache-Control": "no-store"})

    @app.get("/api/plugins/{plugin_id}/shader")
    def plugin_shader(plugin_id: str):
        from fastapi.responses import PlainTextResponse

        return PlainTextResponse(workspace.graphics.shader(plugin_id), headers={"Cache-Control": "no-store"})

    @app.post("/api/plugins/{plugin_id}/approve")
    def plugin_approve(plugin_id: str):
        return workspace.graphics.approve(plugin_id)

    @app.post("/api/plugins/{plugin_id}/revoke")
    def plugin_revoke(plugin_id: str):
        return workspace.graphics.revoke(plugin_id)

    @app.post("/api/plugins/{plugin_id}/run")
    def plugin_run(plugin_id: str, body: Annotated[dict, Body()]):
        return workspace.graphics.run(plugin_id, body)

    @app.get("/api/assets/{path:path}")
    def asset_file(path: str):
        """Imágenes de assets/ que usan las escenas (solo dentro de esa carpeta)."""
        base = paths.assets.resolve()
        target = (base / path).resolve()
        if base not in target.parents or not target.is_file() or target.suffix.lower() not in IMAGE_SUFFIXES:
            raise VeditError("assets.unknown", "Ese recurso no existe.")
        return _file(target)

    # ---- Proyectos -------------------------------------------------------------------------------
    @app.get("/api/projects")
    def list_projects():
        current = workspace.state() if workspace.project else None
        return {"recent": workspace.recent(), "current": current, "projects_dir": str(workspace.projects_dir)}

    @app.post("/api/projects")
    def create_project(body: CreateProject):
        return workspace.create_project(body.name, body.settings.model_dump() if body.settings else None)

    @app.get("/api/projects/local")
    def local_projects():
        return {"projects": workspace.local_projects(), "projects_dir": str(workspace.projects_dir)}

    @app.get("/api/projects/thumb")
    def project_thumb(path: str):
        return _file(workspace.project_thumb(path))

    @app.delete("/api/projects/recent")
    def forget_recent(path: str):
        workspace.forget_recent(path)
        return {"ok": True}

    @app.post("/api/projects/open")
    def open_project(body: OpenProject):
        return workspace.open_project(body.path)

    @app.post("/api/projects/close")
    def close_project():
        workspace.close_project()
        return {"ok": True}

    @app.get("/api/project")
    def get_project():
        return workspace.state()

    # Copias automáticas (el proyecto ya se guarda con cada cambio; esto añade copias de seguridad periódicas)
    @app.get("/api/autosave")
    def autosave_status():
        return workspace.autosave.status()

    @app.put("/api/autosave")
    def autosave_configure(body: AutosaveBody):
        return workspace.autosave.configure(body.enabled, body.minutes)

    @app.post("/api/autosave/now")
    def autosave_now():
        return workspace.autosave.copy_now()

    @app.post("/api/project/undo")
    def undo():
        return workspace.undo()

    @app.post("/api/project/redo")
    def redo():
        return workspace.redo()

    @app.get("/api/project/history")
    def history():
        return {"history": workspace.require().history()}

    # ---- Medios ----------------------------------------------------------------------------------
    @app.get("/api/project/media")
    def media_listing():
        return {"media": workspace.media_listing()}

    @app.post("/api/project/media/import")
    def import_media(body: ImportMedia):
        return workspace.import_media(body.paths)

    @app.delete("/api/project/media/{media_id}")
    def remove_media(media_id: str):
        return workspace.remove_media(media_id)

    @app.post("/api/project/media/relocate")
    def relocate_media(body: RelocateBody):
        return workspace.relocate_folder(body.folder)

    @app.post("/api/project/media/{media_id}/relink")
    def relink_media(media_id: str, body: RelinkBody):
        return workspace.relink_media(media_id, body.path, body.allow_different)

    @app.post("/api/project/frame")
    def save_frame(body: FrameBody):
        return workspace.save_frame(body.time, body.captions)

    @app.post("/api/captions/proofread")
    def captions_proofread():
        return workspace.proofread.start()

    @app.get("/api/captions/translate/languages")
    def captions_translate_languages():
        return {"languages": [{"id": k, "name": v} for k, v in TRANSLATE_LANGUAGES.items()]}

    @app.post("/api/captions/translate")
    def captions_translate(body: TranslateBody):
        """Encola la traducción de los subtítulos con el modelo de lenguaje local."""
        return workspace.translate.start(body.target)

    @app.post("/api/captions/translate/{job_id}/use")
    def captions_translate_use(job_id: str):
        return workspace.translate.use(job_id)

    @app.post("/api/captions/translate/{job_id}/export")
    def captions_translate_export(job_id: str, body: TranslateExportBody):
        return workspace.translate.export(job_id, body.format)

    @app.post("/api/captions/proofread/apply")
    def captions_proofread_apply(body: ProofreadApplyBody):
        return workspace.proofread.apply(body.items)

    @app.post("/api/project/chapters/bar")
    def chapter_bar():
        return workspace.add_chapter_bar()

    # Herramientas de clip (Fase 10): trabajos en segundo plano; su progreso llega por los eventos de trabajos.
    @app.post("/api/project/clips/{clip_id}/stabilize")
    def clip_stabilize(clip_id: str, body: StabilizeBody):
        return workspace.tools.start_stabilize(clip_id, body.smoothing)

    @app.post("/api/project/clips/{clip_id}/scenes")
    def clip_scenes(clip_id: str, body: ScenesBody):
        return workspace.tools.start_scenes(clip_id, body.threshold)

    @app.post("/api/project/clips/{clip_id}/reverse")
    def clip_reverse(clip_id: str):
        return workspace.tools.start_reverse(clip_id)

    @app.post("/api/project/media/{media_id}/retry")
    def retry_media(media_id: str):
        workspace.retry_derived(media_id)
        return {"ok": True}

    def _file(path: Path) -> FileResponse:
        media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"})

    @app.get("/api/media/{media_id}/stream")
    def stream(media_id: str):
        """Proxy si existe; si no, el original cuando el visor lo puede reproducir. Admite Range."""
        media = workspace.media(media_id)
        proxy = workspace.derived_path("proxy", media) if media["probe"]["needs_proxy"] else None
        if proxy:
            return _file(proxy)
        if not media["probe"]["needs_proxy"]:
            if not Path(media["path"]).is_file():
                raise VeditError("media.offline", "No se encuentra el archivo original.", media["path"])
            return _file(Path(media["path"]))
        raise VeditError("media.not_ready", "El proxy de edición aún se está generando.")

    @app.get("/api/media/{media_id}/thumbs")
    def thumbs(media_id: str):
        path = workspace.derived_path("thumbs", workspace.media(media_id))
        if not path:
            raise VeditError("media.not_ready", "Las miniaturas aún no están listas.")
        return _file(path)

    @app.get("/api/media/{media_id}/waveform")
    def waveform(media_id: str):
        path = workspace.derived_path("waveform", workspace.media(media_id))
        if not path:
            raise VeditError("media.not_ready", "La forma de onda aún no está lista.")
        return _file(path)

    # ---- Edición ---------------------------------------------------------------------------------
    @app.post("/api/project/edit")
    def edit(body: Annotated[dict, Body()]):
        """Operación de la línea de tiempo: {"op": "clip.split", ...}. Devuelve el estado y la info creada."""
        return workspace.edit(body)

    @app.post("/api/project/edit-batch")
    def edit_batch(body: Annotated[dict, Body()]):
        """Varias operaciones como UN paso deshacible: {"edits": [...], "label": "..."} (p. ej. un efecto en varios clips)."""
        edits, label = body.get("edits"), body.get("label")
        if not isinstance(edits, list) or not edits or not all(isinstance(e, dict) for e in edits):
            raise VeditError("edit.bad_batch", "Indica las operaciones del lote.")
        if not isinstance(label, str) or not label.strip():
            raise VeditError("edit.bad_batch", "Indica el nombre del paso del historial.")
        return workspace.edit_batch(edits, label.strip())

    # ---- Comentarios -----------------------------------------------------------------------------
    @app.get("/api/project/comments")
    def comments_list():
        return {"comments": workspace.comments()}

    @app.post("/api/project/comments")
    def comments_add(body: CommentBody):
        return workspace.comment_add(body.text, body.type, body.time, body.duration, attachment=body.attachment)

    @app.post("/api/project/comments/on-media")
    def comments_add_on_media(body: MediaCommentBody):
        return workspace.comment_add_on_media(body.text, body.type, body.media_id, body.source_time)

    @app.patch("/api/project/comments/{comment_id}")
    def comments_update(comment_id: str, body: CommentPatch):
        return workspace.comment_update(comment_id, **body.model_dump(exclude_unset=True))

    @app.delete("/api/project/comments/{comment_id}")
    def comments_delete(comment_id: str):
        return workspace.comment_delete(comment_id)

    # ---- Exportación -----------------------------------------------------------------------------
    def _encoder_state(enc: str, unknown_ok: bool = False) -> dict:
        """Si un codificador funciona en este equipo (se probó codificando al arrancar) y, si no, por qué. Sin datos de
        ese codificador (registro sin FFmpeg), `unknown_ok` decide: un formato no se bloquea por lo que no se probó."""
        cap = {c["id"]: c for c in capabilities.get()["capabilities"]}.get(f"encoder.{enc}")
        ok = cap["status"] == "available" if cap else unknown_ok
        return {
            "available": ok,
            "reason": None if ok else ((cap or {}).get("reason") or "No disponible en este equipo."),
        }

    def _offered(enc: str) -> bool:
        """Quick Sync y AMF solo aparecen si su prueba funcionó: en un equipo sin gráfica Intel o AMD no son una opción
        (NVENC se sigue mostrando, desactivado y con el motivo, como hasta ahora)."""
        return enc not in HW_ENCODERS or enc.endswith("_nvenc") or _encoder_state(enc)["available"]

    def _format_state(spec: dict) -> dict:
        """Un formato se puede usar si funciona su códec de audio y, si lleva imagen, al menos uno de sus códecs."""
        codecs = [{"id": c, "label": ENCODER_LABELS[c], "alpha": c in ALPHA_CODECS, "intermediate": c in INTERMEDIATES,
                   **_encoder_state(c, True)} for c in spec["codecs"] if _offered(c)]  # fmt: skip
        problems = [_encoder_state(spec["audio"], True)["reason"]] if spec["audio"] and spec["kind"] != "gif" else []
        if codecs and not any(c["available"] for c in codecs):
            problems.append(codecs[0]["reason"])
        problems = [p for p in problems if p]
        return {"codecs": codecs, "available": not problems, "reason": problems[0] if problems else None}

    @app.post("/api/project/preview-render")
    def preview_render(body: PreviewRenderBody):
        """Renderiza un tramo a 540p con el plan de la exportación (por GPU si NVENC funciona en este equipo)."""
        encoder = "h264_nvenc" if _encoder_state("h264_nvenc")["available"] else "libx264"
        return workspace.start_preview_render(body.start, body.end, encoder, body.check_only)

    @app.get("/api/preview-render/{key}.mp4")
    def preview_render_file(key: str):
        return _file(workspace.preview_file(key))

    @app.get("/api/shortcuts")
    def get_shortcuts():
        """Atajos de teclado cambiados por el usuario (los de fábrica están en la interfaz)."""
        return {"overrides": shortcuts_store.load(settings.data_root)}

    @app.put("/api/shortcuts")
    def put_shortcuts(body: ShortcutsBody):
        return {"overrides": shortcuts_store.save(settings.data_root, body.overrides)}

    @app.get("/api/export/options")
    def export_options():
        return {
            "profiles": workspace.export_profiles(paths.config),
            "encoders": [
                {"id": enc, "label": ENCODER_LABELS[enc], **_encoder_state(enc)} for enc in ENCODERS if _offered(enc)
            ],
            # La matriz de formatos: la ventana solo ofrece lo que cada formato admite y funciona en este equipo.
            "containers": [
                {
                    "id": k,
                    "label": v["label"],
                    "kind": v["kind"],
                    "subtitle_track": bool(v["subs"]) and v["kind"] == "video",
                    "chapters": v["chapters"],
                    "audio": v["audio"],
                    **_format_state(v),
                }
                for k, v in CONTAINERS.items()
            ],  # fmt: skip
            "exports_dir": str(workspace.exports_dir),
        }

    def _overrides(body: ExportBody) -> dict:
        overrides = body.model_dump(exclude={"profile_id", "name", "samples", "profile_name", "description"})
        if overrides.get("container") in CONTAINERS:
            state = _format_state(CONTAINERS[overrides["container"]])
            if not state["available"]:
                raise VeditError(
                    "export.format_unavailable", f"Ese formato no funciona en este equipo: {state['reason']}"
                )
        if overrides.get("encoder") and not _encoder_state(overrides["encoder"])["available"]:
            raise VeditError("export.encoder_unavailable", "Ese codificador no está disponible en este equipo.")
        return overrides

    @app.post("/api/project/export")
    def start_export(body: ExportBody):
        return workspace.start_export(paths.config, body.profile_id, _overrides(body), body.name)

    @app.post("/api/project/export/batch")
    def start_export_batch(body: ExportBatchBody):
        """Varias exportaciones a la vez (formatos o perfiles distintos): se comprueban todas antes de encolar ninguna."""
        items = [(b.profile_id, _overrides(b), b.name) for b in body.items]
        return {"jobs": workspace.start_exports(paths.config, items)}

    @app.post("/api/export/profiles")
    def save_export_profile(body: SaveProfileBody):
        profile = workspace.save_export_profile(paths.config, body.profile_id, _overrides(body), body.profile_name,
                                                body.description)  # fmt: skip
        return {"profile": profile, "profiles": workspace.export_profiles(paths.config)}

    @app.delete("/api/export/profiles/{profile_id}")
    def delete_export_profile(profile_id: str):
        workspace.delete_export_profile(profile_id)
        return {"profiles": workspace.export_profiles(paths.config)}

    @app.post("/api/project/export/estimate")
    def estimate_export(body: EstimateBody):
        """Tamaño estimado con los mismos ajustes que `POST /api/project/export` (no exporta nada)."""
        return workspace.estimate_export(paths.config, body.profile_id, _overrides(body), body.samples)

    @app.get("/api/project/exports")
    def exports_list():
        return {"exports": workspace.exports()}

    # ---- Modelos de IA locales -------------------------------------------------------------------
    @app.get("/api/models")
    def models_listing():
        return speech.models_listing()

    @app.post("/api/models/{model_id}/download")
    def models_download(model_id: str, body: ModelDownload):
        """Solo inicia la descarga si se confirman licencia y tamaño exactos (la interfaz los muestra antes)."""
        return speech.start_download(model_id, body.accept_license, body.accept_bytes)

    @app.post("/api/models/{model_id}/verify")
    def models_verify(model_id: str):
        return speech.start_verify(model_id)

    @app.delete("/api/models/{model_id}")
    def models_uninstall(model_id: str):
        speech.uninstall(model_id)
        return speech.models_listing()

    @app.post("/api/models/active")
    def models_set_active(body: ModelActive):
        speech.set_active(body.model_id)
        return speech.models_listing()

    @app.get("/api/asr/profiles")
    def asr_profiles_list():
        from vedit_ai.asr.profiles import DEFAULT_PROFILE, PROFILES

        return {
            "default": DEFAULT_PROFILE,
            "profiles": [{"id": k, "label": v["label"], "language": v["language"]} for k, v in PROFILES.items()],
        }

    # ---- Subtítulos ------------------------------------------------------------------------------
    @app.get("/api/project/captions")
    def captions_overview():
        return speech.overview()

    @app.post("/api/project/captions/transcribe")
    def captions_transcribe(body: TranscribeBody):
        return speech.start_transcription(
            body.media_id,
            profile=body.profile,
            language=body.language,
            model_id=body.model_id,
            auto_adjust=body.auto_adjust,
            device=body.device,
        )

    @app.post("/api/project/captions/{set_id}/reprocess")
    def captions_reprocess(set_id: str, body: ReprocessBody):
        return speech.start_reprocess(
            set_id,
            body.segment_ids,
            model_id=body.model_id,
            profile=body.profile,
            language=body.language,
            device=body.device,
        )

    @app.get("/api/project/captions/ass")
    def captions_ass(width: int | None = None, height: int | None = None):
        from fastapi.responses import PlainTextResponse

        return PlainTextResponse(speech.ass_text(width, height), headers={"Cache-Control": "no-store"})

    @app.post("/api/project/transcript/cut")
    def transcript_cut(body: TranscriptCut):
        """Edición por transcripción: borra del montaje lo que dicen esas palabras (un paso deshacible)."""
        return speech.cut_words([(w.cue_id, w.word_id) for w in body.words], body.ripple)

    @app.post("/api/project/captions/export")
    def captions_export(body: CaptionExport):
        return speech.export_file(body.format, body.name)

    @app.post("/api/project/captions/style")
    def captions_style(body: StyleBody):
        return speech.apply_style(body.style, body.replace)

    @app.post("/api/captions/ass-preview")
    def captions_ass_preview(body: StylePreviewBody):
        """ASS de una muestra con un estilo en borrador: no cambia el proyecto (vista previa del panel de estilo)."""
        return speech.ass_preview(body.style, body.text)

    @app.get("/api/captions/styles")
    def captions_styles():
        return speech.styles()

    @app.post("/api/captions/styles")
    def captions_save_style(body: SaveStyleBody):
        return speech.save_style(body.id, body.name, body.style, body.description)

    @app.delete("/api/captions/styles/{style_id}")
    def captions_delete_style(style_id: str):
        speech.delete_style(style_id)
        return speech.styles()

    @app.get("/api/fonts/{family}/{style}")
    def font_file(family: str, style: str):
        """Archivo de una fuente incluida (la vista previa de subtítulos con libass las carga desde aquí)."""
        index = json.loads((speech.fonts_dir / "fonts.json").read_text(encoding="utf-8-sig"))
        row = next((r for r in index if r["family"] == family and r["style"] == style), None)
        if row is None:
            raise VeditError("fonts.unknown", "Esa fuente no está instalada.")
        return FileResponse(
            speech.fonts_dir / row["file"], media_type="font/ttf", headers={"Cache-Control": "public, max-age=86400"}
        )

    # ---- Edición asistida por IA -----------------------------------------------------------------
    ai = workspace.ai

    @app.get("/api/ai/status")
    def ai_status():
        return ai.status()

    @app.post("/api/ai/analyze")
    def ai_analyze(body: AnalyzeBody):
        return ai.start_analysis(body.media_id, body.options, body.insights)

    @app.get("/api/ai/plans")
    def ai_plans():
        return {"plans": ai.plans()}

    @app.get("/api/ai/plans/{plan_id}")
    def ai_plan(plan_id: str):
        return ai.plan(plan_id)

    @app.patch("/api/ai/plans/{plan_id}/status")
    def ai_plan_status(plan_id: str, body: PlanStatusBody):
        return ai.set_statuses(plan_id, body.statuses)

    @app.post("/api/ai/plans/{plan_id}/apply")
    def ai_plan_apply(plan_id: str, body: PlanApplyBody):
        return ai.apply(plan_id, body.op_ids, body.ripple)

    @app.post("/api/ai/plans/{plan_id}/review-render")
    def ai_plan_review(plan_id: str, body: PlanReviewBody):
        return ai.review_render(plan_id, body.op_ids, body.profile)

    @app.delete("/api/ai/plans/{plan_id}")
    def ai_plan_delete(plan_id: str):
        ai.delete(plan_id)
        return {"plans": ai.plans()}

    # ---- Gráficos propuestos por la IA ----------------------------------------------------------------
    graphics = workspace.graphics

    @app.get("/api/ai/graphics")
    def ai_graphics():
        return graphics.suggestions()

    @app.post("/api/ai/graphics/suggest")
    def ai_graphics_suggest(body: SuggestGraphicsBody):
        return graphics.start_suggestions(body.use_llm)

    @app.post("/api/ai/graphics/{suggestion_id}/accept")
    def ai_graphics_accept(suggestion_id: str, body: AcceptGraphicBody):
        return graphics.accept(suggestion_id, body.start, body.duration)

    @app.post("/api/ai/graphics/{suggestion_id}/reject")
    def ai_graphics_reject(suggestion_id: str):
        return graphics.reject(suggestion_id)

    # ---- Feedback por marca de tiempo -----------------------------------------------------------------
    feedback = workspace.feedback

    @app.get("/api/ui/welcome")
    def ui_welcome():
        """Si el tutorial de bienvenida ya se vio (etapa 10). Va en los ajustes del servicio, no en el navegador, para que
        sobreviva a las actualizaciones y vaya con la carpeta de datos."""
        return {"seen": workspace.get_setting("ui.welcome_seen") == "1"}

    @app.put("/api/ui/welcome")
    def ui_welcome_set(body: Annotated[dict, Body()]):
        seen = body.get("seen")
        if not isinstance(seen, bool):
            raise VeditError("ui.bad_value", "«seen» debe ser sí o no.")
        workspace.set_setting("ui.welcome_seen", "1" if seen else None)
        return {"seen": seen}

    @app.get("/api/feedback/stickers")
    def feedback_stickers():
        """Stickers incluidos que se pueden adjuntar a un comentario o pedir por su nombre (etapa 11 del plan A–H)."""
        from vedit_ai.feedback.intents import POSITION_LABELS, STICKERS

        return {
            "stickers": [{"key": k, "template": v["template"], "label": v["label"], "positionable": v["positionable"]}
                         for k, v in STICKERS.items()],
            "positions": [{"key": k, "label": v} for k, v in POSITION_LABELS.items()],
        }  # fmt: skip

    @app.get("/api/feedback/proposals")
    def feedback_list(comment_id: str | None = None):
        return feedback.proposals(comment_id)

    @app.post("/api/feedback/interpret")
    def feedback_interpret(body: InterpretBody):
        return feedback.interpret(body.comment_ids, body.use_llm)

    @app.patch("/api/feedback/proposals/{proposal_id}")
    def feedback_revise(proposal_id: str, body: ReviseBody):
        return feedback.revise(proposal_id, body.intent, body.params)

    @app.post("/api/feedback/proposals/{proposal_id}/reject")
    def feedback_reject(proposal_id: str):
        return feedback.reject(proposal_id)

    @app.post("/api/feedback/apply")
    def feedback_apply(body: ProposalIdsBody):
        return feedback.apply(body.proposal_ids, body.confirmed)

    @app.post("/api/feedback/preview")
    def feedback_preview(body: ProposalIdsBody):
        return feedback.preview(body.proposal_ids, body.confirmed, body.profile)

    @app.post("/api/feedback/proposals/{proposal_id}/revert")
    def feedback_revert(proposal_id: str):
        return feedback.revert(proposal_id)

    # ---- Perfiles de edición -------------------------------------------------------------------------
    profiles = workspace.profiles

    @app.get("/api/profiles")
    def profiles_list():
        return profiles.listing()

    @app.post("/api/profiles")
    def profiles_save(body: ProfileSaveBody):
        return profiles.save(body.profile)

    @app.delete("/api/profiles/{profile_id}")
    def profiles_delete(profile_id: str):
        profiles.delete(profile_id)
        return profiles.listing()

    @app.post("/api/project/profile")
    def project_profile_apply(body: ProfileApplyBody):
        return profiles.apply(body.profile_id, canvas=body.canvas, captions=body.captions)

    @app.patch("/api/project/profile")
    def project_profile_update(body: ProfileUpdateBody):
        return profiles.update(body.section, body.values)

    @app.delete("/api/project/profile")
    def project_profile_clear():
        return profiles.clear()

    @app.post("/api/project/profile/reset")
    def project_profile_reset():
        return profiles.reset()

    @app.post("/api/project/profile/save")
    def project_profile_save(body: ProfileFromProjectBody):
        return profiles.save_from_project(body.name)

    # ---- Memoria de estilo ---------------------------------------------------------------------------
    memory = workspace.memory

    @app.get("/api/memory/rules")
    def memory_rules(scope: str | None = None, status: str | None = None):
        return memory.listing(scope, status)

    @app.post("/api/memory/rules")
    def memory_rule_create(body: RuleBody):
        return memory.create(body.model_dump())

    @app.get("/api/memory/rules/{rule_id}")
    def memory_rule_get(rule_id: str):
        return memory.get(rule_id)

    @app.patch("/api/memory/rules/{rule_id}")
    def memory_rule_update(rule_id: str, body: RulePatch):
        return memory.update(rule_id, body.model_dump(exclude_unset=True))

    @app.post("/api/memory/rules/{rule_id}/status")
    def memory_rule_status(rule_id: str, body: RuleStatusBody):
        return memory.set_status(rule_id, body.status, scope=body.scope, scope_key=body.scope_key)

    @app.delete("/api/memory/rules/{rule_id}")
    def memory_rule_delete(rule_id: str):
        memory.delete(rule_id)
        return memory.listing()

    @app.get("/api/memory/effective")
    def memory_effective():
        return memory.effective()

    @app.get("/api/memory/corrections")
    def memory_corrections(kind: str | None = None):
        return {"corrections": memory.corrections(kind)}

    @app.post("/api/memory/corrections")
    def memory_correction(body: CorrectionBody):
        return {"proposed": memory.record(body.kind, body.key, body.value, body.context)}

    @app.post("/api/memory/experiments")
    def memory_experiments(body: ExperimentsBody):
        return memory.set_experiments(body.enabled)

    # ---- Versiones alternativas ----------------------------------------------------------------------------
    versions = workspace.versions

    @app.get("/api/versions")
    def versions_list():
        return versions.listing()

    @app.post("/api/versions")
    def versions_save(body: VersionSaveBody):
        return versions.save(body.name, body.note)

    @app.post("/api/versions/generate")
    def versions_generate(body: VersionGenerateBody):
        return versions.start_generate(body.kind, body.target_s, body.use_llm)

    @app.post("/api/versions/{version_id}/restore")
    def versions_restore(version_id: str):
        return versions.restore(version_id)

    @app.patch("/api/versions/{version_id}")
    def versions_rename(version_id: str, body: VersionRenameBody):
        return versions.rename(version_id, body.name)

    @app.delete("/api/versions/{version_id}")
    def versions_delete(version_id: str):
        return versions.delete(version_id)

    @app.post("/api/versions/{version_id}/export")
    def versions_export(version_id: str, body: VersionExportBody):
        return versions.export(version_id, body.profile_id, body.overrides, body.name)

    # ---- Visión: seguimiento de movimiento -----------------------------------------------------------------
    vision = workspace.vision

    @app.get("/api/vision/tracks")
    def vision_tracks():
        return {"tracks": vision.tracks()}

    @app.post("/api/vision/track")
    def vision_track(body: TrackBody):
        return vision.start_track(body.clip_id, body.box, body.time, body.algorithm)

    @app.get("/api/vision/tracks/{track_id}")
    def vision_track_get(track_id: str, full: bool = False):
        return vision.get(track_id, full)

    @app.delete("/api/vision/tracks/{track_id}")
    def vision_track_delete(track_id: str):
        vision.delete(track_id)
        return {"tracks": vision.tracks()}

    sections = workspace.sections

    @app.get("/api/media/{media_id}/sections")
    def sections_list(media_id: str):
        return {"sections": sections.list(media_id)}

    @app.post("/api/media/{media_id}/sections")
    def sections_add(media_id: str, body: SectionBody):
        return sections.add(media_id, body.start, body.end, body.name)

    @app.post("/api/media/{media_id}/sections/split")
    def sections_split(media_id: str, body: SectionSplitBody):
        return sections.split_equal(media_id, body.every_s)

    @app.post("/api/media/{media_id}/sections/to-timeline")
    def sections_to_timeline(media_id: str, body: SectionsToTimelineBody):
        return sections.to_timeline(media_id, body.section_ids, body.gap_s)

    @app.patch("/api/media/{media_id}/sections/{section_id}")
    def sections_update(media_id: str, section_id: str, body: SectionPatch):
        return sections.update(media_id, section_id, **body.model_dump(exclude_unset=True))

    @app.delete("/api/media/{media_id}/sections/{section_id}")
    def sections_delete(media_id: str, section_id: str):
        return sections.delete(media_id, [section_id])

    @app.get("/api/highlights")
    def highlights_list(media_id: str | None = None):
        return {"searches": sections.highlights_list(media_id)}

    @app.post("/api/highlights")
    def highlights_start(body: HighlightsBody):
        ranges = [r.model_dump() for r in body.ranges] if body.ranges else None
        return sections.start_highlights(body.media_id, body.top, body.use_llm, length_s=body.length_s, ranges=ranges)

    @app.get("/api/highlights/settings")
    def highlights_settings():
        return sections.highlights_settings()

    @app.put("/api/highlights/settings")
    def highlights_settings_set(body: HighlightsSettingsBody):
        return sections.set_default_length(body.default_length_s)

    @app.delete("/api/highlights/{hid}")
    def highlights_delete(hid: str):
        sections.highlights_delete(hid)
        return {"searches": sections.highlights_list()}

    @app.patch("/api/highlights/{hid}")
    def highlights_update(hid: str, body: HighlightSearchBody):
        return sections.update_search(hid, order=body.order, length_s=body.length_s)

    @app.patch("/api/highlights/{hid}/items/{item_id}")
    def highlights_item_update(hid: str, item_id: str, body: HighlightItemBody):
        return sections.update_item(
            hid, item_id, length_s=body.length_s, start=body.start, end=body.end, name=body.name
        )

    @app.delete("/api/highlights/{hid}/items/{item_id}")
    def highlights_item_delete(hid: str, item_id: str):
        return sections.delete_item(hid, item_id)

    @app.post("/api/highlights/{hid}/save")
    def highlights_save(hid: str, body: HighlightsSaveBody):
        return sections.save_as_sections(hid, body.indexes, body.ids)

    diar = workspace.diarization

    @app.get("/api/diarization/info")
    def diarization_info():
        return diar.info()

    @app.get("/api/diarization")
    def diarization_list():
        return {"analyses": diar.list()}

    @app.post("/api/diarization")
    def diarization_start(body: DiarizeBody):
        return diar.start(body.media_id, body.num_speakers, body.threshold)

    @app.get("/api/diarization/{diar_id}")
    def diarization_get(diar_id: str, full: bool = False):
        return diar.get(diar_id, full)

    @app.delete("/api/diarization/{diar_id}")
    def diarization_delete(diar_id: str):
        diar.delete(diar_id)
        return {"analyses": diar.list()}

    @app.post("/api/diarization/{diar_id}/rename")
    def diarization_rename(diar_id: str, body: SpeakerRenameBody):
        return diar.rename(diar_id, body.speaker, body.label)

    @app.post("/api/diarization/{diar_id}/voices")
    def diarization_save_voice(diar_id: str, body: VoiceSaveBody):
        """Guarda la voz de un hablante (con su nombre) para reconocerlo al separar hablantes en cualquier proyecto."""
        return diar.save_voice(diar_id, body.speaker)

    @app.post("/api/voices/from-captions")
    def voices_from_captions(body: VoiceFromCaptionsBody):
        """Guarda la voz de una persona con el audio de los subtítulos elegidos como suyos."""
        return diar.save_voice_from_captions(body.name, [s.model_dump() for s in body.segments])

    @app.get("/api/voices")
    def voices_list():
        return {"voices": diar.voice_listing()}

    @app.delete("/api/voices/{voice_id}")
    def voices_delete(voice_id: str):
        diar.delete_voice(voice_id)
        return {"voices": diar.voice_listing()}

    @app.post("/api/diarization/{diar_id}/apply")
    def diarization_apply(diar_id: str):
        return diar.apply(diar_id)

    @app.post("/api/diarization/clear")
    def diarization_clear(body: MediaIdBody):
        return diar.clear(body.media_id)

    @app.get("/api/vision/faces")
    def vision_faces():
        return {"faces": vision.faces_list()}

    @app.post("/api/vision/faces")
    def vision_faces_start(body: FacesBody):
        return vision.start_faces(body.clip_id)

    @app.get("/api/vision/faces/{faces_id}")
    def vision_faces_get(faces_id: str, full: bool = False):
        return vision.faces_get(faces_id, full)

    @app.delete("/api/vision/faces/{faces_id}")
    def vision_faces_delete(faces_id: str):
        vision.faces_delete(faces_id)
        return {"faces": vision.faces_list()}

    @app.post("/api/vision/faces/{faces_id}/reframe")
    def vision_faces_reframe(faces_id: str, body: ReframeBody):
        return vision.reframe(faces_id, body.person, body.smooth_s, body.zoom)

    @app.post("/api/vision/faces/{faces_id}/mosaic")
    def vision_faces_mosaic(faces_id: str, body: MosaicBody):
        """Pixela las caras del análisis (todas o las elegidas) en el clip analizado: un paso deshacible."""
        return vision.mosaic(faces_id, body.people)

    @app.post("/api/vision/tracks/{track_id}/apply")
    def vision_track_apply(track_id: str, body: TrackApplyBody):
        return vision.apply(track_id, body.mode, body.target_id, body.smooth, body.zoom, (body.offset_x, body.offset_y))

    # ---- Audio -------------------------------------------------------------------------------------
    audio = workspace.audio

    @app.get("/api/audio/clip/{clip_id}/analyze")
    def audio_clip_analyze(clip_id: str):
        return audio.analyze_clip(clip_id)

    @app.get("/api/audio/project/analyze")
    def audio_project_analyze():
        return audio.analyze_project()

    @app.post("/api/audio/denoise")
    def audio_denoise(body: DenoiseBody):
        return audio.denoise(body.clip_ids, body.amount_db)

    @app.get("/api/audio/voice-fx")
    def audio_voice_fx():
        """Efectos de voz disponibles (se aplican con clip.update → params.voice_fx)."""
        return {"effects": [{"id": k, "label": label} for k, (label, _f) in VOICE_FX.items()]}

    @app.get("/api/audio/denoise-model")
    def audio_denoise_model_info():
        return audio.denoise_model_info()

    @app.post("/api/audio/denoise-model")
    def audio_denoise_model(body: DenoiseModelBody):
        return audio.start_denoise_model(body.clip_ids, body.strength_db)

    @app.post("/api/audio/denoise-model/clear")
    def audio_denoise_model_clear(body: ClipIdsBody):
        return audio.clear_denoise_model(body.clip_ids)

    @app.post("/api/audio/ab")
    def audio_ab(body: AbBody):
        return audio.ab_preview(body.clip_id, body.start_s, body.duration_s)

    @app.get("/api/audio/ab/{key}/{which}.wav")
    def audio_ab_file(key: str, which: str):
        return _file(audio.ab_file(key, which))

    @app.post("/api/audio/sync")
    def audio_sync(body: SyncAudioBody):
        """Alinea una grabación externa con el sonido de un clip (correlación, sin modelo) y la coloca vinculada."""
        return audio.sync_external(body.clip_id, body.media_id, body.mute_camera)

    @app.post("/api/multicam")
    def multicam_create(body: MulticamBody):
        """Convierte un clip en multicámara con otras cámaras, sincronizadas por el sonido (sin modelo)."""
        return audio.create_multicam(body.clip_id, body.media_ids)

    @app.post("/api/audio/beats")
    def audio_beats(body: BeatsBody):
        """Marcadores en los tiempos de la música del clip (detección de ritmo sin modelo)."""
        return audio.mark_beats(body.clip_id, body.every)

    @app.post("/api/audio/beats/clear")
    def audio_beats_clear():
        return audio.clear_beats()

    @app.post("/api/audio/duck")
    def audio_duck(body: DuckBody):
        options = body.model_dump(exclude={"music_clip_ids", "voice_clip_ids"})
        return audio.duck(body.music_clip_ids, body.voice_clip_ids, options)

    # ---- Color -------------------------------------------------------------------------------------
    color = workspace.color

    @app.get("/api/color/presets")
    def color_presets(media_id: str | None = None):
        return color.presets(media_id)

    @app.post("/api/color/presets")
    def color_save_preset(body: SavePresetBody):
        return color.save_preset(body.name, body.color, body.description, body.id)

    @app.delete("/api/color/presets/{preset_id}")
    def color_delete_preset(preset_id: str):
        color.delete_preset(preset_id)
        return color.presets()

    @app.get("/api/color/media/{media_id}/profile")
    def color_profile(media_id: str):
        return color.profile(media_id)

    @app.post("/api/color/lut")
    def color_lut(body: ColorBody):
        from fastapi.responses import Response

        return Response(
            color.lut_bytes(body.color), media_type="application/octet-stream", headers={"X-Lut-Size": "33"}
        )

    @app.post("/api/color/auto")
    def color_auto(body: AutoColorBody):
        return color.auto_color(body.clip_ids, body.strength)

    @app.post("/api/color/match")
    def color_match(body: MatchColorBody):
        """Iguala el color de los clips con el de referencia (estadístico, sin modelo): un paso deshacible."""
        return color.match(body.clip_ids, body.reference_id, body.strength)

    @app.post("/api/color/scopes")
    def color_scopes(body: FrameBody):
        """Histograma, forma de onda y vectorscopio del fotograma en `time`, tal como se exportaría."""
        return color.scopes(body.time)

    @app.post("/api/color/export-lut")
    def color_export_lut(body: ExportLutBody):
        return color.export_lut(body.clip_id, body.name)

    @app.post("/api/color/white-balance")
    def color_white_balance(body: WhiteBalanceBody):
        return color.white_balance(body.clip_id, body.time, body.point, body.radius)

    @app.get("/api/exports/{job_id}/stream")
    def export_stream(job_id: str):
        return _file(workspace.export_file(job_id))

    @app.get("/api/exports/cache")
    def export_cache():
        return workspace.render_cache()

    @app.delete("/api/exports/cache")
    def export_cache_clear():
        return workspace.render_cache(clear=True)

    # ---- Trabajos y eventos ----------------------------------------------------------------------
    @app.get("/api/jobs")
    def jobs(all: bool = False):
        project_id = None if all or not workspace.project else workspace.project.document["id"]
        return {"jobs": workspace.queue.list(project_id, limit=100)}

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        job = workspace.queue.cancel(job_id)
        if job is None:
            raise VeditError("job.unknown", "Esa tarea no existe.")
        return job

    @app.post("/api/jobs/{job_id}/retry")
    def retry_job(job_id: str):
        return workspace.retry_job(job_id)

    @app.websocket("/api/events")
    async def ws_events(ws: WebSocket):
        token = ws.query_params.get("token", "")
        if settings.token and not secrets.compare_digest(token, settings.token):
            await ws.close(code=4401)
            return
        await ws.accept()
        await events.serve(ws)

    # En producción la UI compilada se sirve desde el mismo origen (sin CORS).
    ui_dist = paths.root / "app" / "ui" / "dist"
    if (ui_dist / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=ui_dist / "assets"), name="assets")

        @app.get("/")
        def index():
            # Siempre se comprueba (los archivos de assets llevan su huella en el nombre). Sin esto, el navegador o
            # Electron podían reutilizar el index.html de la versión anterior tras actualizar y cargar la interfaz vieja.
            return FileResponse(ui_dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app
