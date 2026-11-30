"""Servicio de versiones alternativas (Fase 9): guardar, restaurar y exportar versiones del montaje, y generar una corta o limpia.

Una versión es una instantánea de la línea de tiempo guardada en el proyecto. Generar una es un trabajo de la cola (puede usar
el modelo de lenguaje local para puntuar las frases); restaurar una es UNA operación deshacible y no borra la versión.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_ai import versions
from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from .jobs.queue import JobContext, JobType

if TYPE_CHECKING:
    from .workspace import Workspace

F = tb.FLICKS_PER_SECOND


class VersionsService:
    def __init__(self, ws: Workspace):
        self.ws = ws

    def job_types(self) -> dict[str, JobType]:
        return {"versions.generate": JobType(self._job_generate)}

    # ---- Consulta y operaciones simples ----------------------------------------------------------
    @staticmethod
    def _view(v: dict, current_duration: int) -> dict:
        clips = sum(len(t["clips"]) for t in v["tracks"])
        return {
            "id": v["id"], "name": v["name"], "kind": v["kind"], "created_at": v["created_at"], "note": v.get("note"),
            "duration": v["duration"], "clips": clips, "meta": v.get("meta") or {},
            "delta": v["duration"] - current_duration,
        }  # fmt: skip

    def listing(self) -> dict:
        from vedit_engine.timeline import timeline_end

        with self.ws.lock:
            doc = self.ws.require().document
            now = timeline_end(doc)
            return {
                "versions": [self._view(v, now) for v in doc.get("versions") or []],
                "current_duration": now,
                "has_captions": any(cs.get("segments") for cs in doc.get("captions") or []),
                "llm": self.ws.speech.llm_status(),
            }

    def save(self, name: str | None, note: str | None = None) -> dict:
        self.ws.edit({"op": "version.save", "name": name, "note": note})
        return self.listing()

    def restore(self, version_id: str) -> dict:
        return self.ws.edit({"op": "version.restore", "version_id": version_id})

    def rename(self, version_id: str, name: str) -> dict:
        self.ws.edit({"op": "version.rename", "version_id": version_id, "name": name})
        return self.listing()

    def delete(self, version_id: str) -> dict:
        self.ws.edit({"op": "version.delete", "version_id": version_id})
        return self.listing()

    # ---- Exportar --------------------------------------------------------------------------------
    def export(self, version_id: str, profile_id: str, overrides: dict, name: str | None = None) -> dict:
        """Exporta una versión sin tocar el montaje actual (con el mismo sistema de exportación de siempre)."""
        with self.ws.lock:
            doc = copy.deepcopy(self.ws.require().document)
            version = next((v for v in doc.get("versions") or [] if v["id"] == version_id), None)
            if version is None:
                raise VeditError("timeline.unknown_version", "Esa versión no existe.", version_id)
            doc["timeline"] = {**doc["timeline"], "tracks": copy.deepcopy(version["tracks"])}
            label = (name or "").strip() or f"{doc['name']} — {version['name']}"
        return self.ws.start_export(self.ws.speech.config_dir, profile_id, overrides, label, document=doc)

    # ---- Generar ---------------------------------------------------------------------------------
    def start_generate(self, kind: str, target_s: float | None, use_llm: bool = True) -> dict:
        if kind not in ("short", "clean"):
            raise VeditError("versions.bad_kind", "La versión debe ser «clean» (limpia) o «short» (corta).")
        if kind == "short" and (target_s is None or target_s < 5):
            raise VeditError(
                "versions.bad_target", "Indica la duración objetivo de la versión corta (al menos 5 segundos)."
            )
        with self.ws.lock:
            project = self.ws.require()
            doc = project.document
            if not any(cs.get("segments") for cs in doc.get("captions") or []):
                raise VeditError(
                    "versions.no_transcript", "Primero transcribe el video: las versiones se basan en lo que se dice."
                )
            project_id, version = doc["id"], project.version
        label = f"Versión corta de {target_s:g} s" if kind == "short" else "Versión limpia"
        return self.ws.queue.submit(
            "versions.generate",
            {"project_id": project_id, "project_version": version, "kind": kind, "target_s": target_s, "use_llm": bool(use_llm)},
            project_id=project_id, resources={"gpu": 1} if use_llm else {"cpu_heavy": 1}, label=label,
        )  # fmt: skip

    @staticmethod
    def _silences(ctx: JobContext, doc: dict) -> dict[str, list[tuple[int, int]]]:
        """Silencios reales del audio de cada medio con subtítulos (los que confirman que una pausa se puede quitar)."""
        from vedit_ai.analysis import AnalysisConfig, detect_silences
        from vedit_engine.media import ffmpeg

        cfg = AnalysisConfig.from_dict({"preset": "tight"})
        out: dict[str, list[tuple[int, int]]] = {}
        for cset in doc.get("captions") or []:
            media = next((m for m in doc["media"] if m["id"] == cset["media_id"]), None)
            if media is None or not Path(media["path"]).is_file() or not (media.get("probe") or {}).get("audio"):
                continue
            ctx.check()
            out[media["id"]] = detect_silences(
                ffmpeg.find_ffmpeg().ffmpeg, Path(media["path"]), noise_db=cfg.noise_db,
                duration_s=(media.get("duration") or 0) / F, on_process=ctx.on_process,
            )  # fmt: skip
        return out

    def _job_generate(self, ctx: JobContext, params: dict) -> dict:
        from .ai_edit import _Scaled

        with self.ws.lock:
            doc = copy.deepcopy(self.ws.require().document)
        notes: list[str] = []
        silences = self._silences(ctx, doc)
        provider_cm = None
        if params["use_llm"] and params["kind"] == "short":
            if self.ws.speech.llm_status()["ready"]:
                provider_cm = self.ws.ai._open_llm(ctx, _Scaled(ctx, 0.0, 0.2))
            else:
                notes.append("El modelo de lenguaje no está instalado: se puntuaron las frases con la heurística.")
        if provider_cm is not None:
            with provider_cm as provider:
                result = versions.generate(doc, params["kind"], params["target_s"], provider, ctx.progress, silences)
        else:
            result = versions.generate(doc, params["kind"], params["target_s"], None, ctx.progress, silences)
        ctx.check()
        meta = result.meta()
        meta["notes"] = [*meta["notes"], *notes]
        with self.ws.lock:
            project = self.ws.require()
            if project.document["id"] != params["project_id"]:
                return {"version_id": None, "reason": "El proyecto ya no está abierto."}
            if project.version != params["project_version"]:
                meta["notes"].append("El montaje cambió mientras se generaba: la versión parte del estado anterior.")
            name = f"Corta ({params['target_s']:g} s)" if params["kind"] == "short" else "Limpia"
            res = self.ws.edit(
                {
                    "op": "version.add",
                    "version": {"name": name, "kind": params["kind"], "tracks": result.tracks, "meta": meta},
                }
            )
        ctx.progress(1.0, None)
        return {
            "version_id": res["info"]["version_id"], "duration_s": round(result.duration / F, 2), "removed_s": round(result.removed / F, 2),
            "reached": result.reached, "dropped": len(result.dropped), "method": result.method, "notes": meta["notes"],
        }  # fmt: skip
