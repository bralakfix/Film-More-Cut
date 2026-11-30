"""Servicio de feedback por marca de tiempo (Fase 7): de comentarios a propuestas con vista previa, confirmación, aplicación
en lote y reversión.

La IA solo PROPONE. Interpretar un comentario no cambia el proyecto; aplicar un lote es UNA operación deshacible que incluye
el estado de los comentarios, así que deshacer la devuelve todo a como estaba.
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_ai import feedback
from vedit_ai.feedback import Interpretation, Planner, build_proposal
from vedit_core.errors import VeditError
from vedit_core.jsonpatch import apply_patch
from vedit_core.timebase import FLICKS_PER_SECOND
from vedit_engine import comments
from vedit_engine.timeline import EditResult, apply_steps, edit_step
from vedit_engine.timeline.model import timeline_end

from .jobs.queue import JobContext, JobType

if TYPE_CHECKING:
    from .workspace import Workspace

OPEN_STATUSES = ("proposed", "blocked", "note")
RESULT_MAX = 300


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _interp(data: dict) -> Interpretation:
    return Interpretation(
        data["intent"], float(data["confidence"]), data["source"], data.get("rationale", ""), data.get("question", ""),
        dict(data.get("params") or {}),
    )  # fmt: skip


class FeedbackService:
    def __init__(self, ws: Workspace):
        self.ws = ws

    def job_types(self) -> dict[str, JobType]:
        return {"feedback.interpret": JobType(self._job_interpret)}

    # ---- Almacén ---------------------------------------------------------------------------------
    def _file(self) -> Path:
        d = self.ws.require().path.parent / "feedback"
        d.mkdir(parents=True, exist_ok=True)
        return d / "proposals.json"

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

    def _state(self, item: dict) -> str | None:
        info = item.get("applied")
        if not info:
            return None
        return "applied" if self.ws.require().operation_state(info["seq"]) == "applied" else "reverted"

    def _view(self, item: dict) -> dict:
        state = self._state(item)
        out = copy.deepcopy(item)
        out["state"] = state
        if state == "applied":
            out["status"] = "applied"
        elif state == "reverted":
            out["status"] = "reverted"
        return out

    def proposals(self, comment_id: str | None = None) -> dict:
        with self.ws.lock:
            items = [self._view(i) for i in self._load()["items"] if comment_id in (None, i["comment_id"])]
            return {"proposals": items, "llm": self.ws.speech.llm_status()}

    def _item(self, data: dict, proposal_id: str) -> dict:
        item = next((i for i in data["items"] if i["id"] == proposal_id), None)
        if item is None:
            raise VeditError("feedback.unknown", "Esa propuesta no existe.")
        return item

    # ---- Contexto de edición (perfil + memoria) --------------------------------------------------
    def _settings(self) -> dict:
        eff = self.ws.memory.effective()["settings"]
        snapshot = self.ws.profiles.applied()
        return {
            "keep_pause_s": (eff.get("analysis.keep_pause_s") or {}).get("value"),
            "confirm_over_s": (eff.get("feedback.confirm_destructive_over_s") or {}).get("value"),
            "tone": ((snapshot or {}).get("profile") or {}).get("tone", ""),
        }  # fmt: skip

    def _planner(self, doc: dict) -> Planner:
        s = self._settings()
        kwargs: dict = {"graphic_params": self.ws.profiles.graphic_params}
        if s["keep_pause_s"] is not None:
            kwargs["keep_pause_s"] = float(s["keep_pause_s"])
        if s["confirm_over_s"] is not None:
            kwargs["confirm_over_s"] = float(s["confirm_over_s"])
        return Planner(doc, **kwargs)

    def _context_text(self, doc: dict, comment: dict) -> str:
        planner = Planner(doc)
        cue = planner.cue_at(comment["time"], 3.0)
        return cue["text"] if cue else ""

    def _speakers_text(self, doc: dict, comment: dict) -> str:
        """Quién habla en el subtítulo señalado y qué hablantes hay (para «está mal etiquetado, es Ana»)."""
        planner = Planner(doc)
        cue = planner.cue_at(comment["time"], 3.0)
        known = planner.speakers_of(cue["set_id"]) if cue else []
        if not known:
            return ""
        return f"lo dice {cue.get('speaker') or 'nadie (sin hablante)'}; hablantes del video: {', '.join(known)}"

    # ---- Interpretar ------------------------------------------------------------------------------
    def interpret(self, comment_ids: list[str] | None = None, use_llm: bool = True) -> dict:
        """Propuestas para los comentarios pendientes (o los indicados). Las reglas responden al instante; lo que no
        reconocen va al modelo de lenguaje local en un trabajo aparte, o queda como nota si no hay modelo."""
        with self.ws.lock:
            project = self.ws.require()
            doc = project.document
            listing = comments.listing(doc)
            data = self._load()
            busy = {
                i["comment_id"] for i in data["items"] if i["status"] in OPEN_STATUSES or self._state(i) == "applied"
            }
            if comment_ids is None:
                targets = [c for c in listing if c["status"] == "pending" and c["id"] not in busy]
            else:
                known = {c["id"]: c for c in listing}
                missing = [c for c in comment_ids if c not in known]
                if missing:
                    raise VeditError("feedback.unknown_comment", "Ese comentario no existe.", missing[0])
                targets = [known[c] for c in comment_ids]
            if not targets:
                return {"proposals": [], "job": None, "message": "No hay comentarios pendientes que interpretar."}
            llm_ready = use_llm and self.ws.speech.llm_status()["ready"]
            new, later = [], []
            for comment in targets:
                if comment.get("attachment"):  # etapa 11: con adjunto, lo que pide es ponerlo; no hace falta el modelo
                    interp = feedback.rules.interpret_attachment(comment["text"], comment["attachment"])
                else:
                    interp = feedback.rules.interpret(comment["text"], comment["type"])
                if interp is None and llm_ready:
                    later.append(comment["id"])
                    continue
                if interp is None:
                    reason = "No reconocí lo que pide el comentario" + (
                        "" if not use_llm else " y el modelo de lenguaje no está instalado"
                    )
                    interp = Interpretation(
                        "none", 0.3, "rules", reason + ".", "¿Qué cambio concreto quieres? Escríbelo con más detalle."
                    )
                new.append(build_proposal(self._planner(doc), comment, interp))
            self._store_new(data, new)
            job = None
            if later:
                job = self.ws.queue.submit(
                    "feedback.interpret", {"project_id": doc["id"], "comment_ids": later}, project_id=doc["id"],
                    resources={"gpu": 1}, label=f"Interpretar {len(later)} comentario{'s' if len(later) != 1 else ''}",
                )  # fmt: skip
            return {"proposals": [self._view(p) for p in new], "job": job, "message": None}

    def _store_new(self, data: dict, new: list[dict]) -> None:
        """Guarda propuestas nuevas; sustituyen a las abiertas (sin aplicar) del mismo comentario."""
        replaced = {p["comment_id"] for p in new}
        data["items"] = [
            i
            for i in data["items"]
            if not (i["comment_id"] in replaced and i["status"] in OPEN_STATUSES and not i.get("applied"))
        ]
        data["items"] += new
        self._save(data)
        self.ws.events.publish({"type": "feedback", "proposals": [p["id"] for p in new]})

    def _job_interpret(self, ctx: JobContext, params: dict) -> dict:
        from .ai_edit import _Scaled

        with self.ws.lock:
            doc = copy.deepcopy(self.ws.require().document)
            listing = {c["id"]: c for c in comments.listing(doc)}
            eff_instructions = [i["text"] for i in self.ws.memory.effective()["instructions"]]
            tone = self._settings()["tone"]
        targets = [listing[c] for c in params["comment_ids"] if c in listing]
        new = []
        scaled = _Scaled(ctx, 0.1, 0.95)
        with self.ws.ai._open_llm(ctx, scaled) as provider:
            for n, comment in enumerate(targets):
                scaled.progress(n / max(1, len(targets)), f"Interpretando el comentario {n + 1} de {len(targets)}…")
                ctx.check()
                try:
                    interp = feedback.llm.interpret(
                        provider, comment["text"], comment["type"], self._context_text(doc, comment), tone=tone, instructions=eff_instructions,
                        speakers=self._speakers_text(doc, comment),
                    )  # fmt: skip
                except VeditError as exc:
                    interp = Interpretation(
                        "none",
                        0.2,
                        "llm",
                        f"El modelo no pudo interpretarlo ({exc.user_message}).",
                        "¿Puedes reescribir el comentario?",
                    )
                with self.ws.lock:
                    new.append(build_proposal(self._planner(self.ws.require().document), comment, interp))
        with self.ws.lock:
            self._store_new(self._load(), new)
        ctx.progress(1.0, None)
        return {"count": len(new)}

    # ---- Revisar una propuesta ---------------------------------------------------------------------
    def revise(self, proposal_id: str, intent: str | None = None, params: dict | None = None) -> dict:
        """El usuario corrige la lectura (otro tipo de cambio o otros parámetros): se vuelve a planificar."""
        with self.ws.lock:
            data = self._load()
            item = self._item(data, proposal_id)
            if item.get("applied") and self._state(item) == "applied":
                raise VeditError("feedback.applied", "Esa propuesta ya está aplicada: deshazla antes de cambiarla.")
            interp = _interp(item["interpretation"])
            if intent:
                if intent not in feedback.INTENTS:
                    raise VeditError("feedback.bad_intent", "Ese tipo de cambio no existe.")
                interp.intent, interp.params = intent, {}
            interp.params.update(params or {})
            interp.source, interp.confidence, interp.question = "user", 1.0, ""
            interp.rationale = "Ajustado por ti."
            doc = self.ws.require().document
            comment = next((c for c in comments.listing(doc) if c["id"] == item["comment_id"]), None)
            if comment is None:
                raise VeditError("feedback.unknown_comment", "El comentario ya no existe.")
            fresh = build_proposal(self._planner(doc), comment, interp)
            fresh["id"] = proposal_id
            data["items"][data["items"].index(item)] = fresh
            self._save(data)
            return self._view(fresh)

    def reject(self, proposal_id: str) -> dict:
        with self.ws.lock:
            data = self._load()
            item = self._item(data, proposal_id)
            if item.get("applied") and self._state(item) == "applied":
                raise VeditError("feedback.applied", "Esa propuesta ya está aplicada: deshazla antes de descartarla.")
            item["status"], item["applied"] = "rejected", None
            self._save(data)
            comment = next(
                (c for c in comments.listing(self.ws.require().document) if c["id"] == item["comment_id"]), None
            )
            if comment and comment["status"] != "rejected":
                self.ws.comment_update(comment["id"], status="rejected", result="Propuesta descartada.")
            return self._view(item)

    # ---- Aplicar en lote ---------------------------------------------------------------------------
    def _replan_step(self, item: dict):
        """Paso que vuelve a planificar la propuesta sobre el documento tal como esté en ese momento del lote."""

        def step(doc: dict) -> EditResult:
            comment = next((c for c in comments.listing(doc) if c["id"] == item["comment_id"]), None)
            if comment is None:
                raise VeditError("feedback.unknown_comment", "Uno de los comentarios ya no existe.")
            fresh = build_proposal(self._planner(doc), comment, _interp(item["interpretation"]))
            if fresh["status"] == "blocked":
                raise VeditError(
                    "feedback.blocked", f"No se puede aplicar «{item['comment_text'][:40]}»: {fresh['blocked_reason']}"
                )  # fmt: skip
            item["_fresh"] = fresh
            result, _ = apply_steps(doc, [edit_step(e) for e in fresh["ops"]], item["comment_text"][:40])
            return EditResult(result.label, result.patch, {"summary": fresh["summary"], "ops": fresh["ops"]})

        return step

    def _batch(self, items: list[dict], doc: dict) -> tuple[EditResult, dict]:
        """El lote: cada propuesta (de la última a la primera en el tiempo) y el estado de su comentario."""
        listing = {c["id"]: c for c in comments.listing(doc)}
        ordered = sorted(items, key=lambda i: listing.get(i["comment_id"], {"time": 0})["time"], reverse=True)
        steps = []
        for item in ordered:
            if item["status"] == "note" or not item["ops"]:
                steps.append(self._note_step(item))
                continue
            steps.append(self._replan_step(item))
            steps.append(self._comment_step(item))
        label = (
            f"Aplicar {len(items)} comentario{'s' if len(items) != 1 else ''}"
            if len(items) != 1
            else f"Comentario: {items[0]['comment_text'][:40]}"
        )
        return apply_steps(doc, steps, label)

    @staticmethod
    def _comment_step(item: dict):
        def step(doc: dict) -> EditResult:
            fresh = item["_fresh"]
            text = "Aplicado: " + "; ".join(fresh["summary"])
            return comments.update_comment(doc, item["comment_id"], status="accepted", result=text[:RESULT_MAX])

        return step

    @staticmethod
    def _note_step(item: dict):
        def step(doc: dict) -> EditResult:
            item["_fresh"] = item
            text = "Nota: " + (item["interpretation"].get("rationale") or "sin cambios en el montaje")
            return comments.update_comment(doc, item["comment_id"], status="processed", result=text[:RESULT_MAX])

        return step

    def _chosen(self, data: dict, ids: list[str], confirmed: list[str]) -> list[dict]:
        if not ids:
            raise VeditError("feedback.nothing_selected", "Elige al menos una propuesta.")
        items = [self._item(data, i) for i in ids]
        for item in items:
            if self._state(item) == "applied":
                raise VeditError("feedback.applied", "Una de las propuestas ya está aplicada.")
            if item["status"] == "blocked":
                raise VeditError("feedback.blocked", f"«{item['comment_text'][:40]}»: {item['blocked_reason']}")
            if item["status"] == "rejected":
                raise VeditError("feedback.rejected", "Una de las propuestas está descartada.")
            if item["needs_confirmation"] and item["id"] not in confirmed:
                raise VeditError(
                    "feedback.needs_confirmation",
                    f"«{item['comment_text'][:40]}» necesita tu confirmación: " + " ".join(item["confirm_reasons"]),
                    item["id"],
                )  # fmt: skip
        return items

    def apply(self, proposal_ids: list[str], confirmed: list[str] | None = None) -> dict:
        with self.ws.lock:
            data = self._load()
            project = self.ws.require()
            items = copy.deepcopy(self._chosen(data, proposal_ids, confirmed or []))
            before = project.document
            result, new_doc = self._batch(items, copy.deepcopy(before))
            project.apply("feedback.apply", result.label, result.patch)
            seq = project.last_operation_seq()
            self.ws._changed()
            stored = {i["id"]: i for i in data["items"]}
            applied = []
            for item in items:
                fresh = item.get("_fresh") or item
                row = stored[item["id"]]
                row["status"] = "applied"
                row["applied"] = {
                    "seq": seq,
                    "at": _now(),
                    "batch": [i["id"] for i in items],
                    "summary": fresh["summary"],
                    "ops": fresh["ops"],
                }
                applied.append(row["id"])
            self._save(data)
            consumed = self.ws.memory.effective().get("used_once", [])
            if consumed:
                self.ws.memory.consume_once(consumed)
            return {
                "applied": applied,
                "label": result.label,
                "version": project.version,
                "seq": seq,
                "proposals": [self._view(stored[i]) for i in applied],
                "state": self.ws.state(),
            }

    def revert(self, proposal_id: str) -> dict:
        """Deshace el lote al que pertenece la propuesta (solo si es el último cambio del proyecto)."""
        with self.ws.lock:
            data = self._load()
            item = self._item(data, proposal_id)
            if self._state(item) != "applied":
                raise VeditError("feedback.not_applied", "Esa propuesta no está aplicada.")
            project = self.ws.require()
            seq = item["applied"]["seq"]
            if project.latest_applied_seq() != seq:
                raise VeditError(
                    "feedback.later_changes",
                    "Hay cambios posteriores a esta aplicación. Deshazlos primero (Ctrl+Z) y vuelve a intentarlo.",
                )  # fmt: skip
            state = self.ws.undo()
            return {
                "state": state,
                "proposals": [
                    self._view(i) for i in self._load()["items"] if (i.get("applied") or {}).get("seq") == seq
                ],
            }

    # ---- Vista previa ------------------------------------------------------------------------------
    PREVIEW_BEFORE_S = 3
    PREVIEW_AFTER_S = 8

    def _preview_range(self, doc: dict, items: list[dict]) -> dict | None:
        """El tramo que rodea los comentarios elegidos (en el montaje con los cambios), o None si no tienen tiempo.
        Exportar el montaje entero para ver un cambio de segundos tardaba minutos en un video largo."""
        listing = {c["id"]: c for c in comments.listing(doc)}
        times = [listing[i["comment_id"]]["time"] for i in items if i["comment_id"] in listing]
        if not times:
            return None
        rate = FLICKS_PER_SECOND
        end = timeline_end(doc)
        start = max(0, min(times) - self.PREVIEW_BEFORE_S * rate)
        return {"start": min(start, max(0, end - rate)), "end": min(end, max(times) + self.PREVIEW_AFTER_S * rate)}

    def preview(
        self, proposal_ids: list[str], confirmed: list[str] | None = None, profile: str = "review-540p"
    ) -> dict:
        """Exporta (en baja resolución) cómo quedaría el montaje con esas propuestas, sin tocar el proyecto."""
        with self.ws.lock:
            data = self._load()
            items = copy.deepcopy(self._chosen(data, proposal_ids, list(proposal_ids)))
            project = self.ws.require()
            doc = copy.deepcopy(project.document)
            result, _ = self._batch(items, doc)
            preview_doc, _ = apply_patch(doc, result.patch)
            span = self._preview_range(preview_doc, items)
            name = f"{project.document['name']} (vista previa de comentarios)"
        overrides = {"range": span} if span else {}
        return self.ws.start_export(self.ws.speech.config_dir, profile, overrides, name, document=preview_doc)
