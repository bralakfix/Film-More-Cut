"""Secciones del medio original y momentos destacados (Fase 9c).

El medio original es el respaldo: nunca cambia. Las secciones son tramos con nombre de su tiempo de origen que se guardan
en el proyecto (operaciones deshacibles) y se pueden añadir a la línea de tiempo juntas o por separado. Los momentos
destacados los propone la IA a partir del audio y de lo que se dice (trabajo de la cola) y se guardan junto al proyecto
(`highlights/<id>.json`); convertirlos en secciones es una operación más.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_ai import highlights
from vedit_ai.versions.generate import transcripts
from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.audio import analysis

from .jobs.queue import JobContext, JobType

if TYPE_CHECKING:
    from .workspace import Workspace

F = tb.FLICKS_PER_SECOND
MIN_PART_S = 5.0  # al dividir, un resto más corto que esto se une a la sección anterior
LENGTH_SETTING = "highlights.default_length_s"  # duración por defecto de cada momento (s)


class SectionsService:
    def __init__(self, ws: Workspace):
        self.ws = ws

    def job_types(self) -> dict[str, JobType]:
        return {"highlights.find": JobType(self._job_find, retry=self._retry_find)}

    def _retry_find(self, job: dict) -> dict:
        """Mismas opciones por `start_highlights` (revalida proyecto, medio y modelo de lenguaje); el resultado es un
        archivo nuevo de búsqueda, no toca el proyecto."""
        p = job["params"]
        self.ws.check_media_unchanged(self._media(p["media_id"]))
        # Tareas anteriores a la etapa 2: sin duración ni tramos guardados, se usan los de por defecto.
        return self.start_highlights(
            p["media_id"], p["top"], p.get("llm_requested", p["use_llm"]), length_s=p.get("length_s"),
            ranges=p.get("ranges"),
        )

    # ---- Secciones -----------------------------------------------------------------------------------
    def _media(self, media_id: str) -> dict:
        media = next((m for m in self.ws.require().document["media"] if m["id"] == media_id), None)
        if media is None:
            raise VeditError("media.unknown", "Ese medio no está en el proyecto.")
        return media

    def list(self, media_id: str) -> list[dict]:
        with self.ws.lock:
            return list(self._media(media_id).get("sections", []))

    def add(self, media_id: str, start: int, end: int, name: str | None = None) -> dict:
        return self.ws.edit({"op": "media.section.add", "media_id": media_id, "start": start, "end": end, "name": name})

    def update(self, media_id: str, section_id: str, **changes) -> dict:
        return self.ws.edit({"op": "media.section.update", "media_id": media_id, "section_id": section_id, **changes})

    def delete(self, media_id: str, section_ids: list[str]) -> dict:
        return self.ws.edit({"op": "media.section.delete", "media_id": media_id, "section_ids": section_ids})

    def split_equal(self, media_id: str, every_s: float) -> dict:
        """Parte el medio en secciones de `every_s` segundos (el resto corto se une a la última)."""
        if not 5 <= every_s <= 3 * 3600:
            raise VeditError("sections.bad_length", "Cada sección debe durar entre 5 segundos y 3 horas.")
        with self.ws.lock:
            media = self._media(media_id)
            if media["kind"] == "image":
                raise VeditError("sections.image", "Una imagen no tiene secciones.")
            total = media.get("duration") or 0
        step = int(every_s * F)
        starts = list(range(0, total, step))
        if len(starts) > 1 and total - starts[-1] < MIN_PART_S * F:
            starts.pop()
        sections = [
            {"start": s, "end": starts[i + 1] if i + 1 < len(starts) else total, "name": f"Parte {i + 1}"}
            for i, s in enumerate(starts)
        ]
        return self.ws.edit(
            {"op": "media.section.add_many", "media_id": media_id, "sections": sections, "origin": "split"}
        )

    def to_timeline(self, media_id: str, section_ids: list[str], gap_s: float = 0.0) -> dict:
        """Añade esas secciones, en ese orden, al final de la línea de tiempo (una sola operación deshacible)."""
        if not 0 <= gap_s <= 60:
            raise VeditError("sections.bad_gap", "La separación debe estar entre 0 y 60 segundos.")
        return self.ws.edit(
            {"op": "media.section.to_timeline", "media_id": media_id, "section_ids": section_ids, "gap": int(gap_s * F)}
        )

    # ---- Momentos destacados -------------------------------------------------------------------------
    # Etapa 2 del plan A–H (docs/plan-modulos-A-H/ETAPA2-DESTACADOS.md): hasta 80 momentos de 5 s a 5 min, tramos de
    # análisis, intervalos finales sin solapes, ids estables, edición de un momento sin regenerar, orden manual y
    # guardado como secciones en el orden mostrado y sin duplicados. Cada búsqueda vive en `highlights/<id>.json`.
    def _dir(self) -> Path:
        d = self.ws.require().path.parent / "highlights"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _file(self, hid: str) -> Path:
        if not hid.isalnum():
            raise VeditError("highlights.unknown", "Esa búsqueda de momentos destacados no existe.")
        return self._dir() / f"{hid}.json"

    @staticmethod
    def _upgrade(data: dict) -> dict:
        """Búsquedas anteriores a la etapa 2: cada momento recibe un id estable (de su posición original), su centro (el
        punto medio) y su duración. Se guarda así en el primer cambio."""
        for i, h in enumerate(data.get("highlights") or []):
            h.setdefault("id", f"h{i}")
            h.setdefault("center", (h["start"] + h["end"]) // 2)
            h.setdefault("length_s", round((h["end"] - h["start"]) / F, 3))
            h.setdefault("range_index", 0)
            h.setdefault("adjust", [])
        return data

    def _load(self, hid: str) -> dict:
        path = self._file(hid)
        if not path.is_file():
            raise VeditError("highlights.unknown", "Esa búsqueda de momentos destacados no existe.")
        return self._upgrade(json.loads(path.read_text(encoding="utf-8")))

    def _write(self, data: dict) -> None:
        """Escritura atómica (archivo temporal y renombrar): nunca queda una búsqueda a medias."""
        path = self._file(data["id"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)

    @staticmethod
    def _ordered(data: dict) -> list[dict]:
        """Orden mostrado: el manual si se guardó uno; si no, cronológico."""
        items = sorted(data.get("highlights") or [], key=lambda h: (h["start"], h["end"]))
        order = data.get("order") or []
        if not order:
            return items
        by_id = {h["id"]: h for h in items}
        first = [by_id[i] for i in order if i in by_id]
        return first + [h for h in items if h["id"] not in set(order)]

    def _view(self, data: dict) -> dict:
        """Lo que ve la interfaz: los momentos en el orden mostrado y sin las señales por segundo (pesan)."""
        out = {k: v for k, v in data.items() if k != "signals"}
        out["highlights"] = self._ordered(data)
        return out

    def highlights_list(self, media_id: str | None = None) -> list[dict]:
        with self.ws.lock:
            out = []
            for f in sorted(self._dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                try:
                    data = self._upgrade(json.loads(f.read_text(encoding="utf-8")))
                except (OSError, ValueError, KeyError):
                    continue
                if media_id is None or data["media_id"] == media_id:
                    out.append(self._view(data))
            return out

    def highlights_delete(self, hid: str) -> None:
        with self.ws.lock:
            self._file(hid).unlink(missing_ok=True)

    # ---- Duración por defecto ---------------------------------------------------------------------------------------
    def default_length(self) -> float:
        value = self.ws.get_setting(LENGTH_SETTING)
        try:
            return highlights.validate_length(float(value)) if value else highlights.DEFAULT_LEN_S
        except (VeditError, ValueError):
            return highlights.DEFAULT_LEN_S

    def highlights_settings(self) -> dict:
        lo, hi = highlights.find.LEN_MIN_S, highlights.find.LEN_MAX_S
        return {
            "default_length_s": self.default_length(), "min_length_s": lo, "max_length_s": hi,
            "max_top": highlights.MAX_TOP, "max_ranges": highlights.find.MAX_RANGES,
        }  # fmt: skip

    def set_default_length(self, length_s: float) -> dict:
        self.ws.set_setting(LENGTH_SETTING, str(highlights.validate_length(length_s)))
        return self.highlights_settings()

    # ---- Buscar --------------------------------------------------------------------------------------------------
    @staticmethod
    def _pairs(ranges) -> list[tuple[float, float]] | None:
        if not ranges:
            return None
        out = []
        for r in ranges:
            if isinstance(r, dict):
                out.append((r.get("start"), r.get("end")))
            else:
                out.append(tuple(r))
        return out

    def start_highlights(
        self, media_id: str, top: int = 10, use_llm: bool = False, length_s: float | None = None, ranges=None
    ) -> dict:
        highlights.validate_top(top)
        length = highlights.validate_length(length_s) if length_s is not None else self.default_length()
        with self.ws.lock:
            project = self.ws.require()
            media = self._media(media_id)
            has_audio = media["kind"] == "audio" or bool((media.get("probe") or {}).get("audio"))
            if not has_audio:
                raise VeditError("highlights.no_audio", "Ese medio no tiene audio: no hay nada que escuchar.")
            if media.get("denoised_from"):
                raise VeditError("highlights.derived", "Elige el medio original, no su audio limpio.")
            if not Path(media["path"]).is_file():
                raise VeditError("media.offline", "No se encuentra el archivo original.", media["path"])
            duration = media.get("duration") or 0
            pairs = self._pairs(ranges)
            normalized = highlights.normalize_ranges(pairs, duration, per_second=F)  # tiempo del medio, en flicks
            llm = bool(use_llm and self.ws.speech.llm_status()["ready"])
            params = {
                "project_id": project.document["id"], "media_id": media_id, "path": media["path"],
                "fingerprint": media["fingerprint"], "duration_s": duration / F, "top": top, "use_llm": llm,
                "length_s": length, "ranges": [[int(a), int(b)] for a, b in normalized] if pairs else None,
                "llm_requested": bool(use_llm),  # para avisar si se pidió el modelo y no estaba listo
                "has_transcript": any(c["media_id"] == media_id for c in project.document.get("captions") or []),
            }  # fmt: skip
            return self.ws.queue.submit(
                "highlights.find", params, project_id=project.document["id"],
                resources={"gpu": 1} if llm else {"cpu_heavy": 1},
                label=f"Buscar momentos destacados en {Path(media['path']).name}",
            )  # fmt: skip

    def _job_find(self, ctx: JobContext, params: dict) -> dict:
        import copy

        from .ai_edit import _Scaled

        t0 = time.perf_counter()
        path = self.ws._check_source(params)
        with self.ws.lock:
            doc = copy.deepcopy(self.ws.require().document)
        tr = next((t for t in transcripts(doc) if t.media_id == params["media_id"]), None)
        ctx.progress(0.02, "Leyendo el audio…")

        def read(start_s: float, duration_s: float):
            return analysis.decode_pcm(path, start_s=start_s, duration_s=duration_s, sr=highlights.find.SR, channels=1)[:, 0]

        ranges_f = params.get("ranges")
        options = {
            "top": params["top"], "length_s": params.get("length_s", highlights.DEFAULT_LEN_S),
            "ranges_s": [(a / F, b / F) for a, b in ranges_f] if ranges_f else None,
            "progress": ctx.progress, "check": ctx.check,
        }  # fmt: skip
        provider_cm = self.ws.ai._open_llm(ctx, _Scaled(ctx, 0.05, 0.25)) if params["use_llm"] else None
        if provider_cm is not None:
            with provider_cm as provider:
                result = highlights.analyze(tr, params["duration_s"], read, provider=provider, **options)
        else:
            result = highlights.analyze(tr, params["duration_s"], read, **options)
        if params.get("llm_requested") and not params["use_llm"]:
            result.notes.insert(
                0, "Se pidió valorar con el modelo de lenguaje, pero no estaba listo: se usó la heurística."
            )
        total = int(round(params["duration_s"] * F))
        data = {
            "version": 2, "id": uuid.uuid4().hex[:12], "media_id": params["media_id"],
            "created_at": datetime.now(UTC).isoformat(), "seconds": round(time.perf_counter() - t0, 1),
            "with_transcript": tr is not None, "notes": result.notes, "top": params["top"],
            "length_s": options["length_s"], "ranges": ranges_f or [[0, total]], "candidates": result.candidates,
            "signals": result.signals.to_json(), "order": [],
            "highlights": [
                {
                    "id": uuid.uuid4().hex[:8], "start": h.start, "end": h.end, "center": h.center,
                    "length_s": h.length_s, "range_index": h.range_index, "score": h.score,
                    "excitement": h.excitement, "content": h.content, "text": h.text, "reasons": h.reasons,
                    "adjust": h.adjust,
                }
                for h in result.highlights
            ],
        }  # fmt: skip
        with self.ws.lock:
            project = self.ws.project
            if project is None or project.document["id"] != params["project_id"]:
                return {"highlights_id": None, "reason": "El proyecto ya no está abierto."}
            self._write(data)
        ctx.progress(1.0, None)
        return {
            "highlights_id": data["id"], "found": len(result.highlights), "notes": result.notes,
            "seconds": data["seconds"],
        }  # fmt: skip

    # ---- Editar sin regenerar ------------------------------------------------------------------------------------
    @staticmethod
    def _item(data: dict, item_id: str) -> dict:
        item = next((h for h in data.get("highlights") or [] if h["id"] == item_id), None)
        if item is None:
            raise VeditError("highlights.unknown_item", "Ese momento ya no está en la búsqueda.")
        return item

    def _label(self, data: dict, item: dict) -> str:
        if item.get("name"):
            return item["name"]
        pos = next(i for i, h in enumerate(self._ordered(data)) if h["id"] == item["id"])
        return f"momento {pos + 1}"

    def _context(self, data: dict):
        """Lo necesario para recalcular bordes: frases de los subtítulos actuales y las señales guardadas."""
        doc = self.ws.require().document
        tr = next((t for t in transcripts(doc) if t.media_id == data["media_id"]), None)
        starts, ends = highlights.sentence_bounds(tr)
        media = self._media(data["media_id"])
        duration_s = (media.get("duration") or 0) / F
        signals = highlights.Signals.from_json(data.get("signals"), duration_s)
        return starts, ends, signals, duration_s

    @staticmethod
    def _limits(data: dict, item: dict, duration_s: float) -> tuple[float, float]:
        """Tramo del momento (s): el de la búsqueda que contiene su centro o, si no, el medio entero."""
        c = item["center"] / F
        for a, b in data.get("ranges") or []:
            if a / F - 1e-6 <= c <= b / F + 1e-6:
                return a / F, b / F
        return 0.0, duration_s

    def update_item(
        self, hid: str, item_id: str, *, length_s: float | None = None, start: int | None = None,
        end: int | None = None, name: str | None = None,
    ) -> dict:  # fmt: skip
        if length_s is not None and (start is not None or end is not None):
            raise VeditError("highlights.bad_argument", "Cambia la duración o el inicio y el fin, no las dos cosas.")
        if (start is None) != (end is None):
            raise VeditError("highlights.bad_argument", "Indica el inicio y el fin.")
        with self.ws.lock:
            data = self._load(hid)
            item = self._item(data, item_id)
            others = [h for h in data["highlights"] if h["id"] != item_id]
            if start is not None:
                self._set_manual(data, item, others, int(start), int(end))
            elif length_s is not None:
                self._set_length(data, item, others, highlights.validate_length(length_s))
            if name is not None:
                clean = " ".join(str(name).split())[:80]
                if clean:
                    item["name"] = clean
                else:
                    item.pop("name", None)
            self._write(data)
            return self._view(data)

    def _set_manual(self, data: dict, item: dict, others: list[dict], start: int, end: int) -> None:
        """Inicio y fin a mano: 5 s–5 min, dentro del medio y sin pisar otro momento (no se recorta: se rechaza)."""
        duration = self._media(data["media_id"]).get("duration") or 0
        if not 0 <= start < end <= duration:
            raise VeditError("highlights.bad_range", "El momento debe estar dentro del medio y empezar antes de acabar.")
        lo, hi = highlights.find.LEN_MIN_S, highlights.find.LEN_MAX_S
        if not lo - 1e-6 <= (end - start) / F <= hi + 1e-6:
            raise VeditError("highlights.bad_length", "Cada momento debe durar entre 5 segundos y 5 minutos.")
        for o in others:
            if start < o["end"] and end > o["start"]:
                raise VeditError("highlights.overlap", f"Pisa el {self._label(data, o)}: ajústalo para que no se solapen.")
        item.update(start=start, end=end, length_s=round((end - start) / F, 3), adjust=["Ajustado a mano."])
        if not start <= item["center"] <= end:
            item["center"] = (start + end) // 2

    def _set_length(self, data: dict, item: dict, others: list[dict], length: float) -> None:
        """Nueva duración alrededor de su centro, con las mismas reglas de contexto. Si pisaría a un vecino se recorta
        hasta el borde de ese vecino (que NO cambia); si así quedan menos de 5 s, se rechaza y se dice cuánto cabe."""
        starts, ends, signals, duration_s = self._context(data)
        lo_lim, hi_lim = self._limits(data, item, duration_s)
        c = item["center"] / F
        before = [o for o in others if o["end"] / F <= c + 1e-6]
        after = [o for o in others if o["start"] / F >= c - 1e-6]
        if len(before) + len(after) < len(others):
            inside = next(o for o in others if o not in before and o not in after)
            raise VeditError("highlights.overlap", f"Su centro está dentro del {self._label(data, inside)}.")
        room_lo = max([lo_lim, *(o["end"] / F for o in before)])
        room_hi = min([hi_lim, *(o["start"] / F for o in after)])
        lo, hi, notes = highlights.fit_window(c, length, lo_lim, hi_lim, starts, ends, signals.quiet_points())
        trimmed = []
        if lo < room_lo - 1e-6:
            lo = room_lo
            trimmed.append(max(before, key=lambda o: o["end"]))
        if hi > room_hi + 1e-6:
            hi = room_hi
            trimmed.append(min(after, key=lambda o: o["start"]))
        if hi - lo < highlights.find.LEN_MIN_S - 1e-6:
            raise VeditError(
                "highlights.overlap",
                f"Con esa duración pisaría a otro momento: aquí caben como mucho {room_hi - room_lo:.1f} s.".replace(".", ",", 1),
            )
        for o in trimmed:
            notes.append(f"Recortado hasta el borde del {self._label(data, o)} para no pisarlo.")
        item.update(start=int(round(lo * F)), end=int(round(hi * F)), length_s=length, adjust=notes)

    def delete_item(self, hid: str, item_id: str) -> dict:
        with self.ws.lock:
            data = self._load(hid)
            item = self._item(data, item_id)
            data["highlights"] = [h for h in data["highlights"] if h["id"] != item["id"]]
            data["order"] = [i for i in data.get("order") or [] if i != item["id"]]
            self._write(data)
            return self._view(data)

    def update_search(self, hid: str, *, order: list[str] | None = None, length_s: float | None = None) -> dict:
        """`order`: orden manual (todos los ids, una vez cada uno). `length_s`: nueva duración para TODOS, recalculada
        desde sus centros sin volver a analizar el audio y con las mismas reglas de solape."""
        with self.ws.lock:
            data = self._load(hid)
            if order is not None:
                ids = [h["id"] for h in data["highlights"]]
                if sorted(order) != sorted(ids):
                    raise VeditError("highlights.bad_order", "El orden debe incluir cada momento de la búsqueda una vez.")
                data["order"] = list(order)
            if length_s is not None:
                self._relength_all(data, highlights.validate_length(length_s))
            self._write(data)
            return self._view(data)

    def _relength_all(self, data: dict, length: float) -> None:
        """Primero se vuelven a espaciar los centros guardados (al menos la NUEVA duración, de más a menos puntuados):
        los que no caben se descartan con nota. Después, las mismas fronteras entre vecinos que al buscar."""
        starts, ends, signals, duration_s = self._context(data)
        items, over = highlights.space_out([(h["center"] / F, h["score"], h) for h in data["highlights"]], length)
        fitted = highlights.fit_many(
            [(h["center"] / F, *self._limits(data, h, duration_s)) for h in items], length, starts, ends, signals
        )
        spans = [
            highlights.Span(lo, hi, h["center"] / F, h["score"], key=h, notes=notes)
            for h, (lo, hi, notes) in zip(items, fitted, strict=True)
        ]
        kept, dropped = highlights.resolve_overlaps(spans, ends, signals)
        for s in kept:
            s.key.update(start=int(round(s.lo * F)), end=int(round(s.hi * F)), length_s=length, adjust=s.notes)
        dropped = [*({"key": h} for h in over), *({"key": s.key} for s in dropped)]
        if dropped:
            gone = {d["key"]["id"] for d in dropped}
            data["highlights"] = [h for h in data["highlights"] if h["id"] not in gone]
            data["order"] = [i for i in data.get("order") or [] if i not in gone]
            data.setdefault("notes", []).append(
                f"Al cambiar la duración a {length:g} s se descartaron {len(dropped)} momentos (los menos puntuados): no "
                "cabían sin pisar a otro."
            )
        data["length_s"] = length

    # ---- Guardar como secciones ----------------------------------------------------------------------------------
    def save_as_sections(self, hid: str, indexes: list[int] | None = None, ids: list[str] | None = None) -> dict:
        """Guarda esos momentos (por defecto todos) como secciones del medio, en el ORDEN MOSTRADO, saltándose los que
        ya están guardados (su sección sigue existiendo). `indexes` se refiere a la lista mostrada."""
        with self.ws.lock:
            data = self._load(hid)
            ordered = self._ordered(data)
            if ids is not None:
                wanted = set(ids)
                chosen = [(n, h) for n, h in enumerate(ordered) if h["id"] in wanted]
            elif indexes is not None:
                chosen = [(i, ordered[i]) for i in indexes if 0 <= i < len(ordered)]
            else:
                chosen = list(enumerate(ordered))
            if not chosen:
                raise VeditError("highlights.nothing", "No hay momentos que guardar.")
            existing = {s["id"] for s in self._media(data["media_id"]).get("sections") or []}
            fresh = [(n, h) for n, h in chosen if h.get("section_id") not in existing]
            if not fresh:
                raise VeditError("highlights.already_saved", "Esos momentos ya están guardados como secciones.")
            sections = [
                {"start": h["start"], "end": h["end"], "name": h.get("name") or f"Destacado {n + 1}", "score": h["score"],
                 "reasons": h["reasons"], "text": h["text"]}
                for n, h in fresh
            ]  # fmt: skip
            result = self.ws.edit(
                {"op": "media.section.add_many", "media_id": data["media_id"], "sections": sections, "origin": "highlight"}
            )
            for (_n, h), sid in zip(fresh, result["info"]["section_ids"], strict=True):
                h["section_id"] = sid
            self._write(data)
            return result
