"""Traducción de subtítulos con el modelo de lenguaje local (Fase 13, sin modelos nuevos).

Un trabajo de la cola traduce los subtítulos del proyecto. Con su resultado se puede exportar el SRT/VTT traducido sin tocar
el proyecto, o usar la traducción en el montaje (sustituye los subtítulos de cada medio en UN paso que se deshace)."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING

from vedit_ai.llm.translate import LANGUAGES, translate
from vedit_core.errors import VeditError
from vedit_engine.captions.model import join_words
from vedit_engine.captions.translation import translated_set

from .ai_edit import _Scaled
from .jobs.queue import JobContext, JobType
from .subtitles import _new_id

if TYPE_CHECKING:
    from .workspace import Workspace


class TranslateService:
    def __init__(self, ws: Workspace):
        self.ws = ws

    def job_types(self) -> dict[str, JobType]:
        return {"captions.translate": JobType(self._job_translate)}

    def start(self, target: str) -> dict:
        if target not in LANGUAGES:
            raise VeditError("translate.bad_language", f"Idioma no admitido. Elige uno de: {', '.join(LANGUAGES)}.")
        if not self.ws.speech.llm_status().get("ready"):
            raise VeditError(
                "llm.not_installed", "Hace falta el modelo de lenguaje local para traducir (panel «Modelos de IA»)."
            )
        with self.ws.lock:
            doc = self.ws.require().document
            sets = [
                {"set_id": s["id"], "segments": [{"segment_id": g["id"], "text": join_words(g["words"])}
                                                 for g in s["segments"] if g["words"]]}
                for s in doc.get("captions") or []
            ]  # fmt: skip
            count = sum(len(s["segments"]) for s in sets)
            if not count:
                raise VeditError("captions.none", "No hay subtítulos que traducir: genera la transcripción primero.")
            same = [s for s in doc.get("captions") or [] if s.get("language") == target]
            if len(same) == len(doc.get("captions") or []):
                raise VeditError("translate.same_language", f"Los subtítulos ya están en {LANGUAGES[target]}.")
            return self.ws.queue.submit(
                "captions.translate", {"project_id": doc["id"], "target": target, "sets": sets},
                project_id=doc["id"], resources={"gpu": 1}, label=f"Traducir {count} subtítulos al {LANGUAGES[target]}",
            )  # fmt: skip

    def _job_translate(self, ctx: JobContext, params: dict) -> dict:
        total = max(1, sum(len(s["segments"]) for s in params["sets"]))
        done, out = 0, {}
        with self.ws.ai._open_llm(ctx, _Scaled(ctx, 0.0, 0.05)) as provider:
            for s in params["sets"]:
                share = len(s["segments"]) / total
                scaled = _Scaled(ctx, 0.05 + 0.93 * done, 0.05 + 0.93 * (done + share))
                out[s["set_id"]] = translate(provider, s["segments"], params["target"], scaled.progress, ctx.check)
                done += share
            stats = provider.stats()
        ctx.progress(1.0, None)
        return {
            "target": params["target"],
            "sets": out,
            "translated": sum(len(r["translations"]) for r in out.values()),
            "reviewed": sum(r["reviewed"] for r in out.values()),
            "llm": stats,
        }

    def _translated_doc(self, job_id: str) -> tuple[dict, dict, int]:
        """(copia del documento con los subtítulos traducidos, resultado del trabajo, subtítulos sin traducir)."""
        job = self.ws.queue.get(job_id)
        doc = copy.deepcopy(self.ws.require().document)
        if not job or job["type"] != "captions.translate" or job["status"] != "done" or job["project_id"] != doc["id"]:
            raise VeditError("translate.unknown", "Esa traducción no existe o no ha terminado.")
        result = job["result"]
        missing = 0
        captions = []
        for cset in doc.get("captions") or []:
            translations = (result["sets"].get(cset["id"]) or {}).get("translations") or {}
            if translations:
                cset, lost = translated_set(cset, translations, result["target"], _new_id)
                missing += lost
            captions.append(cset)
        return {**doc, "captions": captions}, result, missing

    def use(self, job_id: str) -> dict:
        """Sustituye los subtítulos del proyecto por la traducción: un solo paso deshacible."""
        with self.ws.lock:
            doc, result, missing = self._translated_doc(job_id)
            changed = [s for s in doc["captions"] if (s.get("source") or {}).get("translated_from") is not None]
            if not changed:
                raise VeditError("translate.empty", "La traducción no cambió ningún subtítulo.")
            edits = [{"op": "captions.set", "set": s} for s in changed]
            state = self.ws.edit_batch(edits, f"Traducir subtítulos al {LANGUAGES[result['target']]}")
        return {**state, "untranslated": missing}

    def export(self, job_id: str, fmt: str) -> dict:
        """El SRT/VTT/ASS traducido, en la carpeta de exportación, sin tocar el proyecto."""
        with self.ws.lock:
            doc, result, missing = self._translated_doc(job_id)
            written = self.ws.speech.write_cues(doc, fmt, f"{doc['name']} ({result['target']})")
        return {**written, "untranslated": missing}
