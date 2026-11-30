"""Corrección de subtítulos con el modelo de lenguaje local (Fase 10b): un trabajo de la cola propone correcciones y
la interfaz deja aceptarlas o rechazarlas una a una; las aceptadas se aplican como UNA operación deshacible."""

from __future__ import annotations

from typing import TYPE_CHECKING

from vedit_ai.llm.proofread import proofread
from vedit_core.errors import VeditError
from vedit_engine.captions.model import join_words

from .ai_edit import _Scaled
from .jobs.queue import JobContext, JobType

if TYPE_CHECKING:
    from .workspace import Workspace


class ProofreadService:
    def __init__(self, ws: Workspace):
        self.ws = ws

    def job_types(self) -> dict[str, JobType]:
        return {"captions.proofread": JobType(self._job_proofread)}

    def start(self) -> dict:
        if not self.ws.speech.llm_status().get("ready"):
            raise VeditError(
                "llm.not_installed",
                "Hace falta el modelo de lenguaje local para revisar los subtítulos (panel «Modelos de IA»).",
            )
        with self.ws.lock:
            doc = self.ws.require().document
            segments = [
                {"set_id": s["id"], "segment_id": seg["id"], "text": join_words(seg["words"])}
                for s in doc.get("captions") or []
                for seg in s["segments"]
                if seg["words"]
            ]
            if not segments:
                raise VeditError("captions.none", "No hay subtítulos que revisar: genera la transcripción primero.")
            return self.ws.queue.submit(
                "captions.proofread", {"project_id": doc["id"], "segments": segments},
                project_id=doc["id"], resources={"gpu": 1}, label=f"Revisar {len(segments)} subtítulos",
            )  # fmt: skip

    def _job_proofread(self, ctx: JobContext, params: dict) -> dict:
        scaled = _Scaled(ctx, 0.0, 0.98)
        with self.ws.ai._open_llm(ctx, _Scaled(ctx, 0.0, 0.05)) as provider:
            result = proofread(provider, params["segments"], scaled.progress, ctx.check)
            result["llm"] = provider.stats()
        ctx.progress(1.0, None)
        return result

    def apply(self, items: list[dict]) -> dict:
        """Aplica las correcciones aceptadas. Las de un subtítulo que cambió desde la revisión se omiten."""
        if not items:
            raise VeditError("captions.nothing_selected", "No hay correcciones elegidas.")
        with self.ws.lock:
            doc = self.ws.require().document
            current = {
                (s["id"], seg["id"]): join_words(seg["words"]) for s in doc.get("captions") or [] for seg in s["segments"]
            }
            edits, skipped = [], 0
            for it in items:
                now = current.get((it.get("set_id"), it.get("segment_id")))
                if now is None or " ".join(now.split()) != " ".join(str(it.get("original", "")).split()):
                    skipped += 1
                    continue
                edits.append({"op": "caption.edit_text", "set_id": it["set_id"], "segment_id": it["segment_id"],
                              "text": it["text"]})  # fmt: skip
            if not edits:
                raise VeditError("captions.stale", "Esos subtítulos cambiaron desde la revisión: vuelve a revisarlos.")
            label = "Corregir subtítulo" if len(edits) == 1 else f"Corregir {len(edits)} subtítulos"
            state = self.ws.edit_batch(edits, label)
        return {"applied": len(edits), "skipped": skipped, "version": state["version"]}


__all__ = ["ProofreadService"]
