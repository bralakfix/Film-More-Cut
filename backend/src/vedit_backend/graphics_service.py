"""Servicio de gráficos, efectos y transiciones (Fase 6): catálogo de plugins, propuestas de gráficos de la IA y
ejecución de plugins con código aprobados por el usuario."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_ai.graphics import find_candidates, refine, select, sentences_from_words
from vedit_ai.graphics.suggest import DEFAULT_SECONDS, new_id
from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.plugins import discover
from vedit_engine.timeline import source_ranges_to_timeline

from .jobs.queue import JobContext, JobType
from .plugins import host

if TYPE_CHECKING:
    from .workspace import Workspace

F = tb.FLICKS_PER_SECOND
STATUSES = ("proposed", "accepted", "rejected")


class GraphicsService:
    def __init__(self, ws: Workspace, plugins_dir: Path, config_dir: Path):
        self.ws = ws
        self.plugins_dir = plugins_dir
        self.approvals = host.Approvals(config_dir / "plugin-approvals.json")

    def job_types(self) -> dict[str, JobType]:
        return {"ai.graphics": JobType(self._job_suggest)}

    # ---- Plugins ---------------------------------------------------------------------------------
    def records(self, available: set[str] | None = None):
        return discover(self.plugins_dir, available)

    def record(self, plugin_id: str, available: set[str] | None = None):
        rec = next((r for r in self.records(available) if r.id == plugin_id), None)
        if rec is None:
            raise VeditError("plugins.unknown", f"El plugin «{plugin_id}» no está instalado.", plugin_id)
        return rec

    def listing(self, available: set[str] | None = None) -> list[dict]:
        out = []
        for rec in self.records(available):
            row = rec.to_dict()
            if rec.entry.get("kind") == "python":
                row["approved"] = self.approvals.is_approved(rec) if rec.source == "user" else True
            row["has_card"] = self.card_file(rec) is not None
            out.append(row)
        return out

    @staticmethod
    def card_file(rec) -> Path | None:
        """Vista previa de la tarjeta de la biblioteca (`preview.webp` junto al manifiesto), si el plugin la trae."""
        if rec.folder is None:
            return None
        file = rec.folder / "preview.webp"
        return file if file.is_file() else None

    def card(self, plugin_id: str) -> Path:
        file = self.card_file(self.record(plugin_id))
        if file is None:
            raise VeditError("plugins.no_card", "Ese plugin no tiene vista previa de tarjeta.", plugin_id)
        return file

    def shader(self, plugin_id: str) -> str:
        rec = self.record(plugin_id)
        if rec.status != "loaded" or "preview_shader" not in rec.entry:
            raise VeditError("plugins.no_shader", "Ese plugin no tiene vista previa en pantalla.", plugin_id)
        return rec.read_file(rec.entry["preview_shader"])

    def approve(self, plugin_id: str) -> dict:
        rec = self.record(plugin_id)
        if rec.entry.get("kind") != "python" or rec.status not in ("needs_approval", "loaded"):
            raise VeditError("plugins.not_runnable", "Solo se aprueban plugins con código que no estén rechazados.")
        self.approvals.approve(rec)
        return {"id": plugin_id, "approved": True, "permissions": rec.manifest["permissions"]}

    def revoke(self, plugin_id: str) -> dict:
        self.approvals.revoke(plugin_id)
        return {"id": plugin_id, "approved": False}

    def run(self, plugin_id: str, payload: dict) -> dict:
        rec = self.record(plugin_id)
        project = None
        if "fs.read:project" in (rec.manifest or {}).get("permissions", []):
            with self.ws.lock:
                project = self.ws.require().document
        return host.run_plugin(rec, self.approvals, payload, project=project)

    # ---- Propuestas de gráficos ------------------------------------------------------------------
    def _file(self) -> Path:
        d = self.ws.require().path.parent / "graphics"
        d.mkdir(parents=True, exist_ok=True)
        return d / "suggestions.json"

    def _load(self) -> dict:
        path = self._file()
        if not path.is_file():
            return {"items": []}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"items": []}

    def _save(self, data: dict) -> None:
        path = self._file()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)

    def suggestions(self) -> dict:
        with self.ws.lock:
            data = self._load()
            llm = self.ws.speech.llm_status()
            return {**data, "llm": llm, "has_captions": bool(self.ws.require().document.get("captions"))}

    def start_suggestions(self, use_llm: bool = True) -> dict:
        with self.ws.lock:
            project = self.ws.require()
            doc = project.document
            if not any(cs.get("segments") for cs in doc.get("captions") or []):
                raise VeditError(
                    "graphics.no_transcript",
                    "Primero transcribe el video: las propuestas se basan en lo que se dice.",
                )
            project_id, version = doc["id"], project.version
        return self.ws.queue.submit(
            "ai.graphics",
            {"project_id": project_id, "project_version": version, "use_llm": bool(use_llm)},
            project_id=project_id,
            resources={"cpu_heavy": 1},
            label="Buscar ideas para gráficos",
        )

    def _job_suggest(self, ctx: JobContext, params: dict) -> dict:
        t0 = time.perf_counter()
        with self.ws.lock:
            doc = json.loads(json.dumps(self.ws.require().document))
        items: list[dict] = []
        notes: list[str] = []
        ctx.progress(0.05, "Leyendo la transcripción…")
        for cset in doc.get("captions") or []:
            words = [
                {"text": w["text"], "start": w["start"], "end": w["end"]}
                for seg in cset["segments"]
                for w in seg["words"]
            ]
            sentences = sentences_from_words(words)
            candidates = find_candidates(sentences)

            def timeline_start(sentence, mid=cset["media_id"]):
                ranges = source_ranges_to_timeline(doc, mid, [(sentence.start, sentence.end)])
                return ranges[0][0] / F if ranges else None

            chosen = select(candidates, timeline_start)
            for cand in chosen:
                ranges = source_ranges_to_timeline(doc, cset["media_id"], [(cand.sentence.start, cand.sentence.end)])
                start = ranges[0][0]
                length = ranges[0][1] - ranges[0][0]
                duration = int(min(max(2.5 * F, length + 1.5 * F), DEFAULT_SECONDS * F))
                items.append(
                    {
                        "id": new_id(),
                        "kind": cand.kind,
                        "template": cand.template,
                        "params": cand.params,
                        "start": start,
                        "duration": duration,
                        "source_text": cand.sentence.text,
                        "reason": cand.reason,
                        "confidence": cand.confidence,
                        "status": "proposed",
                        "llm": None,
                        "_fields": cand.fields,
                        "_context": cand.context,
                    }
                )
        disabled = set(self.ws.memory.value("graphics.disabled_kinds", []) or [])
        if disabled:
            skipped = [i for i in items if i["kind"] in disabled]
            items = [i for i in items if i["kind"] not in disabled]
            if skipped:
                notes.append(
                    f"No se proponen {len(skipped)} gráficos de tipos que descartaste antes (regla de tu memoria)."
                )
        discarded = 0
        if params.get("use_llm") and items:
            if not self.ws.speech.llm_status()["ready"]:
                notes.append("El modelo de lenguaje no está instalado: se usaron solo los detectores.")
            else:
                from .ai_edit import _Scaled  # el mismo reparto de progreso que el análisis de voz

                scaled = _Scaled(ctx, 0.15, 0.97)
                try:
                    with self.ws.ai._open_llm(ctx, scaled) as provider:
                        for n, item in enumerate(items):
                            scaled.progress(n / len(items), f"Redactando el gráfico {n + 1} de {len(items)}…")
                            ctx.check()
                            cand = _Fake(item)
                            res = refine(cand, provider)
                            item["llm"] = {"keep": res["keep"], "reason": res["reason"]}
                            item["params"] = res["params"]
                        notes.append(f"Etiquetas redactadas con {provider.model_id}.")
                except VeditError as exc:
                    notes.append(f"El modelo de lenguaje no se pudo usar ({exc.user_message}): quedan los textos base.")
            kept = [i for i in items if not (i["llm"] and not i["llm"]["keep"])]
            discarded = len(items) - len(kept)
            items = kept
        for item in items:
            item.pop("_fields", None)
            item.pop("_context", None)
        with self.ws.lock:
            self._save(
                {
                    "created_at": datetime.now(UTC).isoformat(),
                    "project_version": params["project_version"],
                    "items": items,
                    "notes": notes,
                    "discarded_by_model": discarded,
                }
            )
        ctx.progress(1.0, None)
        return {
            "count": len(items),
            "discarded_by_model": discarded,
            "notes": notes,
            "total_s": round(time.perf_counter() - t0, 1),
        }

    def _item(self, data: dict, suggestion_id: str) -> dict:
        item = next((i for i in data["items"] if i["id"] == suggestion_id), None)
        if item is None:
            raise VeditError("graphics.unknown", "Esa propuesta no existe.")
        return item

    def reject(self, suggestion_id: str) -> dict:
        with self.ws.lock:
            data = self._load()
            item = self._item(data, suggestion_id)
            first = item["status"] != "rejected"
            item["status"] = "rejected"
            self._save(data)
            if first:
                self.ws.memory.record("reject:graphic", str(item["kind"]), None, {"suggestion_id": suggestion_id})
            return data

    def accept(self, suggestion_id: str, start: int | None = None, duration: int | None = None) -> dict:
        """Añade el gráfico propuesto al montaje como UNA operación deshacible, marcado como `ai_suggested`."""
        with self.ws.lock:
            data = self._load()
            item = self._item(data, suggestion_id)
            if item["status"] == "accepted":
                raise VeditError("graphics.accepted", "Esa propuesta ya se aceptó.")
            result = self.ws.edit(
                {
                    "op": "graphic.add",
                    "template": {"id": item["template"], "params": item["params"]},
                    "start": start if start is not None else item["start"],
                    "duration": duration if duration is not None else item["duration"],
                    "origin": "ai_suggested",
                }
            )
            item["status"] = "accepted"
            item["clip_id"] = result["info"]["clip_id"]
            self._save(data)
            return {"suggestion": item, "edit": result}


class _Fake:
    """Adaptador mínimo para pasar una propuesta guardada a `refine`."""

    def __init__(self, item: dict):
        self.template = item["template"]
        self.params = item["params"]
        self.fields = item["_fields"]
        self.context = item["_context"]
