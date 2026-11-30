"""Servicio de edición asistida por IA (Fase 4): análisis de la voz, planes de edición, revisión y aplicación.

La IA solo PROPONE: el análisis produce un EditPlan (archivo JSON junto al proyecto) y aplicarlo es una única operación
deshacible de la línea de tiempo. Nada cambia el proyecto hasta que se acepta y se aplica.
"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_ai.analysis import AnalysisConfig, FrameGrid, detect_silences, from_asr_result, presets
from vedit_ai.llm import LlamaServer, LLMProvider
from vedit_ai.planner import analyze, plan_problems
from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_core.jsonpatch import apply_patch
from vedit_engine.media import ffmpeg
from vedit_engine.timeline import apply_edit, source_ranges_to_timeline, timeline_end

from .jobs.queue import JobContext, JobType

if TYPE_CHECKING:
    from .subtitles import SubtitleService
    from .workspace import Workspace

F = tb.FLICKS_PER_SECOND
ANALYSIS_PROFILE = "es-MX-literal"
USER_STATUSES = ("proposed", "accepted", "rejected")
LLM_OVERHEAD_MB = 1500  # caché de contexto y buffers por encima de los pesos


class _Scaled:
    """Contexto de trabajo que reparte el progreso de un paso en un tramo [lo, hi] del total."""

    def __init__(self, ctx: JobContext, lo: float, hi: float):
        self.ctx, self.lo, self.hi = ctx, lo, hi

    def progress(self, fraction: float, message: str | None = None) -> None:
        self.ctx.progress(self.lo + (self.hi - self.lo) * max(0.0, min(1.0, fraction)), message)

    def on_process(self, proc) -> None:
        self.ctx.on_process(proc)

    def check(self) -> None:
        self.ctx.check()


class AiEditService:
    def __init__(self, ws: Workspace, speech: SubtitleService):
        self.ws = ws
        self.speech = speech

    def job_types(self) -> dict[str, JobType]:
        return {"ai.analyze": JobType(self._job_analyze)}

    # ---- Estado --------------------------------------------------------------------------------
    def status(self) -> dict:
        llm = self.speech.llm_status()
        asr = self.speech.active_asr()
        return {
            "asr_model": asr,
            "llm": llm,
            "presets": presets(),
            "can_analyze": asr is not None,
            "defaults": self.ws.memory.defaults(),
            "network": "Todo el análisis se hace en este equipo; no se envía nada a internet.",
        }

    # ---- Análisis ------------------------------------------------------------------------------
    def start_analysis(self, media_id: str, options: dict | None = None, insights: bool = False) -> dict:
        options = dict(options or {})
        defaults = (
            self.ws.memory.defaults()
        )  # tu forma habitual de editar (memoria y perfil) rellena lo que no se indicó
        chosen = dict(options)
        for key in ("preset", "min_pause_s", "keep_pause_s", "keep_fillers"):
            if options.get(key) is None and f"analysis.{key}" in defaults:
                options[key] = defaults[f"analysis.{key}"]
        if "preset" in chosen:
            self.ws.memory.note_choice("analysis.preset", chosen["preset"], "balanced")
        if chosen.get("min_pause_s") is not None:
            base = AnalysisConfig.from_dict({"preset": options.get("preset")}).min_pause_s
            self.ws.memory.note_choice("analysis.min_pause_s", chosen["min_pause_s"], base)
        try:
            cfg = AnalysisConfig.from_dict(options)
        except (ValueError, TypeError) as exc:
            raise VeditError("analysis.bad_config", "La configuración del análisis no es válida.", str(exc)) from exc
        ws = self.ws
        with ws.lock:
            project = ws.require()
            media = ws.media(media_id)
            if media["kind"] == "image" or not media["probe"].get("audio"):
                raise VeditError("analysis.no_audio", "Ese medio no tiene audio que analizar.")
            if not Path(media["path"]).is_file():
                raise VeditError("media.offline", "No se encuentra el archivo original.", media["path"])
            project_id = project.document["id"]
            version = project.version
            grid_rate = self._grid_rate(project.document, media)
        model_id = self.speech.active_asr()
        if model_id is None:
            raise VeditError(
                "models.none_installed",
                "No hay ningún modelo de voz instalado. Descarga uno desde el panel de modelos.",
            )
        dev, why = self.speech.choose_device(self.speech.models.model(model_id))
        name = Path(media["path"]).name
        return ws.queue.submit(
            "ai.analyze",
            {
                "project_id": project_id,
                "project_version": version,
                "media_id": media_id,
                "path": media["path"],
                "fingerprint": media["fingerprint"],
                "duration": media.get("duration", 0),
                "model_id": model_id,
                "profile": ANALYSIS_PROFILE,
                "language": None,
                "device": dev,
                "device_reason": why,
                "config": cfg.to_dict(),
                "insights": bool(insights),
                "fps": [grid_rate.numerator, grid_rate.denominator],
                "name": name,
            },
            project_id=project_id,
            resources={"gpu": 1} if dev == "cuda" else {"cpu_heavy": 2},
            label=f"Analizar la voz de {name}",
        )

    @staticmethod
    def _grid_rate(doc: dict, media: dict) -> Fraction:
        """Rejilla de fotogramas del plan: la del proyecto si ya tiene clips; si no, la del propio vídeo."""
        fps = doc["settings"]["fps"]
        project_rate = Fraction(fps["num"], fps["den"])
        has_clips = any(t["clips"] for t in doc["timeline"]["tracks"])
        video = (media.get("probe") or {}).get("video")
        if not has_clips and video and video.get("fps"):
            return Fraction(video["fps"]["num"], video["fps"]["den"])
        return project_rate

    def _llm_layers(self, model: dict) -> tuple[int, str]:
        """Capas del modelo que caben en la GPU libre. Devuelve (capas, motivo)."""
        if not self.ws.hardware.gpu_for_ai():  # etapa 13: el usuario reservó la GPU
            return 0, "la GPU está reservada en tus ajustes de recursos: se usa la CPU (más lento)"
        gpu = self.speech.gpu_info()
        est = model.get("est_vram_mb", 6000)
        if not gpu:
            return 0, "sin GPU NVIDIA: se usa la CPU (más lento)"
        free = gpu["vram_free_mb"]
        if free >= est + 300:
            return 99, f"todo en la GPU ({free} MB libres)"
        per_layer = max(60, (est - LLM_OVERHEAD_MB) // 37)
        layers = max(0, (free - LLM_OVERHEAD_MB) // per_layer)
        if layers < 6:
            return 0, f"solo {free} MB libres en la GPU: se usa la CPU (más lento)"
        return int(layers), f"parte del modelo en la GPU ({free} MB libres)"

    @contextmanager
    def _open_llm(self, ctx: JobContext, scaled: _Scaled) -> Iterator[LLMProvider]:
        model_id = self.speech.active_llm()
        exe = self.speech.llm_runtime_exe()
        if model_id is None or exe is None:
            raise VeditError("llm.not_installed", "El modelo de lenguaje no está instalado.")
        model = self.speech.models.model(model_id)
        layers, why = self._llm_layers(model)
        if layers == 0:
            info = self.ws.hardware.detect()
            if info.get("cpu_ai_available") is False:  # ADR-0017: sin AVX2 la IA por CPU no se intenta
                raise VeditError("llm.no_cpu_ai", info.get("cpu_ai_reason") or "Este procesador no puede ejecutar la IA de texto.")
        scaled.progress(0.0, f"Cargando el modelo de lenguaje ({why})…")
        gguf = self.speech.models.installed_file(model_id, ".gguf")  # el de la versión instalada, no el del catálogo
        server = LlamaServer(
            exe,
            gguf,
            ctx=8192,
            gpu_layers=layers,
            threads=self.ws.hardware.ai_threads() or None,  # etapa 13: None = lo que decida llama.cpp
            log_path=self.ws.temp_dir / "llama-server.log",
            on_process=ctx.on_process,
        )
        try:
            server.start(check_cancel=ctx.check)
            yield LLMProvider(server, model_id)
        finally:
            server.stop()  # libera la VRAM para Whisper

    def _job_analyze(self, ctx: JobContext, params: dict) -> dict:
        import time

        t0 = time.perf_counter()
        cfg = AnalysisConfig.from_dict(params["config"])
        duration = params["duration"]
        timings: dict = {}
        # 1) Transcripción literal (con caché por huella/modelo/perfil)
        t = time.perf_counter()
        result, cached = self.speech._run_asr(_Scaled(ctx, 0.0, 0.5), params, None)  # type: ignore[arg-type]
        timings["asr_s"] = round(time.perf_counter() - t, 1)
        tr = from_asr_result(result, params["media_id"], duration)
        if not tr.words:
            return {
                "plan_id": None,
                "reason": "No se detectó voz en el audio: no hay nada que analizar.",
                "timings": timings,
            }
        # 2) Silencio del audio (independiente de la transcripción)
        ctx.progress(0.52, "Midiendo el silencio del audio…")
        t = time.perf_counter()
        silences = detect_silences(
            ffmpeg.find_ffmpeg().ffmpeg,
            Path(params["path"]),
            noise_db=cfg.noise_db,
            duration_s=duration / F,
            on_process=ctx.on_process,
        )
        timings["silence_s"] = round(time.perf_counter() - t, 1)
        # 3) Detectores → plan (+ modelo de lenguaje si hay casos dudosos o se pidió resumen)
        ctx.progress(0.58, "Buscando pausas, muletillas y repeticiones…")
        llm_ready = self.speech.llm_status()["ready"]
        scaled = _Scaled(ctx, 0.6, 0.97)
        rate = Fraction(*params["fps"])
        t = time.perf_counter()
        plan = analyze(
            tr,
            cfg,
            FrameGrid(rate),
            silences=silences,
            project_id=params["project_id"],
            project_version=params["project_version"],
            llm_factory=(lambda: self._open_llm(ctx, scaled))
            if llm_ready and (cfg.use_llm or params["insights"])
            else None,
            insights=params["insights"],
            analysis={
                "media": params["name"],
                "fingerprint": params["fingerprint"],
                "asr": {
                    "model_id": params["model_id"],
                    "profile": params["profile"],
                    "device": result.get("engine", {}).get("device"),
                    "cached": cached,
                    "stats": result.get("stats"),
                },
                "silence_zones": len(silences),
            },
            progress=scaled.progress,
        )
        timings["plan_s"] = round(time.perf_counter() - t, 1)
        if (cfg.use_llm or params["insights"]) and not llm_ready:
            plan["analysis"]["llm"] = {
                "skipped": "El modelo de lenguaje no está instalado; se usaron solo los detectores."
            }
        timings["total_s"] = round(time.perf_counter() - t0, 1)
        plan["analysis"]["timings"] = timings
        with self.ws.lock:
            self._save(plan)
        ctx.progress(1.0, None)
        return {
            "plan_id": plan["id"],
            "summary": plan["analysis"]["summary"],
            "llm": plan["analysis"].get("llm"),
            "timings": timings,
        }

    # ---- Almacén de planes ---------------------------------------------------------------------
    def _dir(self) -> Path:
        d = self.ws.require().path.parent / "plans"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _file(self, plan_id: str) -> Path:
        if not plan_id.isalnum():
            raise VeditError("plan.unknown", "Ese plan no existe.")
        return self._dir() / f"{plan_id}.json"

    def _save(self, plan: dict) -> None:
        path = self._file(plan["id"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)

    def _load(self, plan_id: str) -> dict:
        path = self._file(plan_id)
        if not path.is_file():
            raise VeditError("plan.unknown", "Ese plan no existe.")
        return json.loads(path.read_text(encoding="utf-8"))

    def _applied_state(self, plan: dict) -> str | None:
        """None si no se aplicó; «applied» si sigue aplicado; «reverted» si se deshizo."""
        info = plan.get("applied")
        if not info:
            return None
        state = self.ws.require().operation_state(info["seq"])
        return "applied" if state == "applied" else "reverted"

    def _view(self, plan: dict, full: bool) -> dict:
        state = self._applied_state(plan)
        applied_ids = set((plan.get("applied") or {}).get("operation_ids", []))
        out = copy.deepcopy(plan)
        for op in out["operations"]:
            if op["id"] in applied_ids:
                # Si se deshizo la aplicación, los cambios vuelven a estar aceptados (se pueden revisar y reaplicar).
                op["status"] = "applied" if state == "applied" else "accepted"
        out["state"] = state
        counts: dict[str, int] = {}
        for op in out["operations"]:
            counts[op["status"]] = counts.get(op["status"], 0) + 1
        out["status_counts"] = counts
        if not full:
            out.pop("operations")
            out.pop("insights", None)
        return out

    def plans(self) -> list[dict]:
        with self.ws.lock:
            out = []
            for f in sorted(self._dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                try:
                    out.append(self._view(json.loads(f.read_text(encoding="utf-8")), full=False))
                except (ValueError, KeyError, OSError):
                    continue  # archivo dañado: no rompe la lista
            return out

    def plan(self, plan_id: str) -> dict:
        with self.ws.lock:
            plan = self._load(plan_id)
            view = self._view(plan, full=True)
            doc = self.ws.require().document
            media_id = plan.get("media_id")
            view["timeline"] = {
                op["id"]: [
                    [s, e]
                    for s, e in source_ranges_to_timeline(
                        doc, media_id, [(op["source_ref"]["start"], op["source_ref"]["end"])]
                    )
                ]
                for op in plan["operations"]
                if op["op"] == "remove_range"
            }
            view["timeline_duration"] = timeline_end(doc)
            return view

    def set_statuses(self, plan_id: str, statuses: dict[str, str]) -> dict:
        with self.ws.lock:
            plan = self._load(plan_id)
            if self._applied_state(plan) == "applied":
                raise VeditError("plan.applied", "El plan ya está aplicado: deshaz el cambio para volver a revisarlo.")
            known = {op["id"]: op for op in plan["operations"]}
            for op_id, status in statuses.items():
                if status == "rejected" and op_id in known and known[op_id]["status"] != "rejected":
                    kind = (known[op_id].get("params") or {}).get("kind")
                    if known[op_id].get("category") == "filler" and kind:
                        self.ws.memory.record("reject:ai_cut", f"filler:{kind}", None, {"plan_id": plan_id})
                if op_id not in known:
                    raise VeditError("plan.unknown_op", f"El cambio {op_id} no existe en este plan.")
                if status not in USER_STATUSES:
                    raise VeditError("plan.bad_status", "El estado debe ser proposed, accepted o rejected.")
            if self._applied_state(plan) == "reverted":
                # Se deshizo la aplicación: los cambios vuelven a estar «aceptados» y el plan se puede revisar de nuevo.
                for op in plan["operations"]:
                    if op["status"] == "applied":
                        op["status"] = "accepted"
                plan["applied"] = None
            for op_id, status in statuses.items():
                known[op_id]["status"] = status
            self._save(plan)
            return self._view(plan, full=True)

    def delete(self, plan_id: str) -> None:
        with self.ws.lock:
            self._file(plan_id).unlink(missing_ok=True)

    # ---- Aplicar -------------------------------------------------------------------------------
    def _selected(self, plan: dict, op_ids: list[str] | None) -> list[dict]:
        ops = plan["operations"]
        if op_ids is None:
            chosen = [o for o in ops if o["status"] in ("accepted", "applied", "reverted")]
        else:
            wanted = set(op_ids)
            unknown = wanted - {o["id"] for o in ops}
            if unknown:
                raise VeditError("plan.unknown_op", f"Cambios que no existen en el plan: {', '.join(sorted(unknown))}")
            chosen = [o for o in ops if o["id"] in wanted]
        chosen = [o for o in chosen if o["op"] == "remove_range"]
        if not chosen:
            raise VeditError("plan.nothing_selected", "No hay ningún cambio aceptado que aplicar.")
        return chosen

    def _edit_for(self, doc: dict, plan: dict, ops: list[dict], ripple: bool) -> dict:
        """La edición de la línea de tiempo equivalente a los cambios elegidos (se calcula contra el estado actual)."""
        media_id = plan["media_id"]
        if not any(m["id"] == media_id for m in doc["media"]):
            raise VeditError("plan.media_missing", "El medio analizado ya no está en el proyecto.")
        source = [(o["source_ref"]["start"], o["source_ref"]["end"]) for o in ops]
        ranges = source_ranges_to_timeline(doc, media_id, source)
        if not ranges:
            raise VeditError(
                "plan.not_on_timeline",
                "Esos tramos no están en la línea de tiempo. Coloca el medio en la línea de tiempo y vuelve a aplicar.",
            )
        return {
            "op": "timeline.remove_ranges",
            "ranges": [{"start": s, "end": e} for s, e in ranges],
            "ripple": ripple,
            "label": f"Aplicar plan de IA ({len(ops)} cambio{'s' if len(ops) != 1 else ''})",
        }

    def apply(self, plan_id: str, op_ids: list[str] | None = None, ripple: bool = True) -> dict:
        with self.ws.lock:
            plan = self._load(plan_id)
            if self._applied_state(plan) == "applied":
                raise VeditError(
                    "plan.applied", "Este plan ya está aplicado. Deshaz el cambio si quieres volver a aplicarlo."
                )
            problems = plan_problems(plan)
            if problems:
                raise VeditError("plan.invalid", "El plan de edición no es válido.", "; ".join(problems[:5]))
            ops = self._selected(plan, op_ids)
            project = self.ws.require()
            before = timeline_end(project.document)
            edit = self._edit_for(project.document, plan, ops, ripple)
            result = self.ws.edit(edit)
            seq = project.last_operation_seq()
            ids = {o["id"] for o in ops}
            for o in plan["operations"]:
                if o["id"] in ids:
                    o["status"] = "applied"
            plan["applied"] = {
                "seq": seq,
                "at": datetime.now(UTC).isoformat(),
                "operation_ids": sorted(ids),
                "ripple": ripple,
            }
            self._save(plan)
            after = timeline_end(project.document)
            return {
                "applied": len(ids),
                "label": result["label"],
                "removed_s": round((before - after) / F, 2)
                if ripple
                else round(result["info"]["removed_flicks"] / F, 2),
                "timeline_before_s": round(before / F, 2),
                "timeline_after_s": round(after / F, 2),
                "version": result["version"],
            }

    # ---- Versión de revisión -------------------------------------------------------------------
    def review_render(self, plan_id: str, op_ids: list[str] | None, profile: str = "review-540p") -> dict:
        """Exporta (en el perfil de revisión rápida) cómo quedaría el montaje con los cambios elegidos, sin tocar el
        proyecto: sirve para escuchar el resultado antes de aplicar."""
        with self.ws.lock:
            plan = self._load(plan_id)
            ops = self._selected(plan, op_ids)
            project = self.ws.require()
            doc = copy.deepcopy(project.document)
            edit = self._edit_for(doc, plan, ops, True)
            patch = apply_edit(doc, edit).patch
            preview_doc, _ = apply_patch(doc, patch)
            name = f"{project.document['name']} (revisión de plan)"
        return self.ws.start_export(self.speech.config_dir, profile, {}, name, document=preview_doc)


def new_plan_id() -> str:
    return uuid.uuid4().hex[:12]
