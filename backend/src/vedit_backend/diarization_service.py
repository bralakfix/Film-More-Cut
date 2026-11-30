"""Servicio de diarización (Fase 9b): quién habla en un medio y etiquetado de sus subtítulos por hablante.

Separar hablantes es un trabajo de la cola (sherpa-onnx en CPU); el resultado se guarda junto al proyecto
(`diarization/<id>.json`, en tiempo de origen) y etiquetar los subtítulos es UNA operación deshacible (`captions.set`).
"""

from __future__ import annotations

import copy
import json
import logging
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_ai import diarization
from vedit_ai.diarization import voices as voiceprints
from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.captions.ops import with_speaker_colors

from .jobs.queue import JobContext, JobType
from .voice_library import VoiceLibrary

if TYPE_CHECKING:
    from .workspace import Workspace

F = tb.FLICKS_PER_SECOND
log = logging.getLogger(__name__)
MAX_SAMPLE_SEGMENTS = 60  # subtítulos como muestra de una voz (bastan unos pocos)
NEAREST_S = 0.3  # una palabra fuera de todo turno se asigna al más cercano si está a menos de esto


def _default_label(i: int) -> str:
    return f"Hablante {i + 1}"


class DiarizationService:
    def __init__(self, ws: Workspace):
        self.ws = ws
        # Voces guardadas por el usuario (para todos los proyectos): reconocer a quien habla al separar hablantes.
        self.voices = VoiceLibrary(ws.data_dir / "memory" / "voces")

    def job_types(self) -> dict[str, JobType]:
        return {"diarization.run": JobType(self._job_run, retry=self._retry_run)}

    def _retry_run(self, job: dict) -> dict:
        """Mismas opciones por `start` (revalida proyecto, medio y modelo); el resultado es un análisis nuevo guardado
        aparte: no cambia los subtítulos hasta que el usuario lo aplica."""
        p = job["params"]
        self.ws.check_media_unchanged(self.ws.media(p["media_id"]))
        return self.start(p["media_id"], p["num_speakers"], p["threshold"])

    # ---- Almacén ---------------------------------------------------------------------------------
    def _dir(self) -> Path:
        d = self.ws.require().path.parent / "diarization"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _file(self, diar_id: str) -> Path:
        if not diar_id.isalnum():
            raise VeditError("diarization.unknown", "Ese análisis de hablantes no existe.")
        return self._dir() / f"{diar_id}.json"

    def _load(self, diar_id: str) -> dict:
        path = self._file(diar_id)
        if not path.is_file():
            raise VeditError("diarization.unknown", "Ese análisis de hablantes no existe.")
        return json.loads(path.read_text(encoding="utf-8"))

    def _save(self, data: dict) -> None:
        self._file(data["id"]).write_text(json.dumps(data), encoding="utf-8")

    @staticmethod
    def _summary(d: dict) -> dict:
        prints = d.get("prints") or {}
        speakers = [{**s, "has_print": str(s["id"]) in prints} for s in d["speakers"]]
        return {k: v for k, v in d.items() if k not in ("turns", "prints")} | {
            "turn_count": len(d["turns"]),
            "speakers": speakers,
        }

    def list(self) -> list[dict]:
        with self.ws.lock:
            out = []
            for f in sorted(self._dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                try:
                    out.append(self._summary(json.loads(f.read_text(encoding="utf-8"))))
                except (OSError, ValueError):
                    continue
            return out

    def get(self, diar_id: str, full: bool = False) -> dict:
        with self.ws.lock:
            data = self._load(diar_id)
            return data if full else self._summary(data)

    def delete(self, diar_id: str) -> None:
        with self.ws.lock:
            self._file(diar_id).unlink(missing_ok=True)

    # ---- Modelo ----------------------------------------------------------------------------------
    def _model_dir(self) -> Path:
        models = self.ws.speech.models
        installed = models.installed_ids("diarization")
        if not installed:
            raise VeditError(
                "models.not_installed",
                "Falta el modelo de diarización (34 MB, licencias MIT y Apache-2.0). Descárgalo desde el panel de modelos.",
            )
        return models.path(installed[0])

    def info(self) -> dict:
        models = self.ws.speech.models
        installed = models.installed_ids("diarization")
        catalog = [m for m in models.list() if m["kind"] == "diarization"]
        return {
            "installed": bool(installed),
            "model_id": installed[0] if installed else (catalog[0]["id"] if catalog else None),
            "max_speakers": diarization.MAX_SPEAKERS,
            "default_threshold": diarization.DEFAULT_THRESHOLD,
        }

    # ---- Separar ---------------------------------------------------------------------------------
    def start(
        self, media_id: str, num_speakers: int | None = None, threshold: float = diarization.DEFAULT_THRESHOLD
    ) -> dict:
        if num_speakers is not None and not 1 <= num_speakers <= diarization.MAX_SPEAKERS:
            raise VeditError(
                "diarization.bad_speakers", f"El número de personas debe estar entre 1 y {diarization.MAX_SPEAKERS}."
            )
        if not 0.1 <= threshold <= 0.95:
            raise VeditError("diarization.bad_threshold", "El umbral debe estar entre 0,1 y 0,95.")
        model = self._model_dir()
        with self.ws.lock:
            project = self.ws.require()
            media = next((m for m in project.document["media"] if m["id"] == media_id), None)
            if media is None:
                raise VeditError("media.unknown", "Ese medio no está en el proyecto.")
            has_audio = media["kind"] != "image" and bool((media.get("probe") or {}).get("audio"))
            if media.get("denoised_from") or not has_audio:
                raise VeditError("diarization.no_audio", "Ese medio no tiene audio con voz que separar.")
            if not Path(media["path"]).is_file():
                raise VeditError("media.offline", "No se encuentra el archivo original.", media["path"])
            params = {
                "project_id": project.document["id"], "media_id": media_id, "path": media["path"],
                "fingerprint": media["fingerprint"], "model_dir": str(model), "num_speakers": num_speakers,
                "threshold": threshold, "duration_s": (media.get("duration") or 0) / F,
            }  # fmt: skip
            return self.ws.queue.submit(
                "diarization.run", params, project_id=project.document["id"], resources={"cpu_heavy": 1},
                label=f"Separar hablantes de {Path(media['path']).name}",
            )  # fmt: skip

    def _job_run(self, ctx: JobContext, params: dict) -> dict:
        t0 = time.perf_counter()
        path = self.ws._check_source(params)
        ctx.progress(0.02, "Leyendo el audio…")
        samples = diarization.decode(path, on_process=ctx.on_process)
        ctx.check()
        turns = diarization.diarize(
            Path(params["model_dir"]), samples, params["num_speakers"], params["threshold"],
            lambda f: ctx.progress(0.05 + 0.93 * f, "Separando hablantes…"), ctx.check,
        )  # fmt: skip
        ctx.check()
        # Huella de cada voz y reconocimiento con las voces guardadas: por grupo y, después, por intervención (corrige
        # que la separación junte dos voces). Si fallara, se separa igual, sin nombres.
        prints: dict[int, list[float]] = {}
        recognized: dict[int, dict] = {}
        try:
            ctx.progress(0.98, "Reconociendo voces…")
            library = self.voices.voices()
            prints = voiceprints.speaker_prints(Path(params["model_dir"]), samples, turns)
            recognized = voiceprints.match(prints, library)
            if library:
                turns, recognized = voiceprints.recognize_turns(
                    Path(params["model_dir"]), samples, turns, library, recognized
                )
                prints = voiceprints.speaker_prints(
                    Path(params["model_dir"]), samples, turns
                )  # con los turnos corregidos
        except Exception:  # noqa: BLE001 - el reconocimiento es un extra: no tumba la separación
            log.exception("No se pudieron reconocer las voces")
        ctx.check()
        seconds: dict[int, float] = {}
        for t in turns:
            seconds[t.speaker] = seconds.get(t.speaker, 0.0) + (t.end - t.start)
        data = {
            "id": uuid.uuid4().hex[:12], "media_id": params["media_id"], "created_at": datetime.now(UTC).isoformat(),
            "num_speakers_requested": params["num_speakers"], "threshold": params["threshold"],
            "audio_s": round(len(samples) / diarization.sherpa.RATE, 2), "seconds": round(time.perf_counter() - t0, 2),
            "speakers": [
                {"id": s, "label": recognized[s]["name"] if s in recognized else _default_label(s),
                 "speech_s": round(seconds[s], 2), **({"recognized": recognized[s]} if s in recognized else {})}
                for s in sorted(seconds)
            ],
            "prints": {str(s): v for s, v in prints.items()},
            "turns": [{"start": round(t.start, 3), "end": round(t.end, 3), "speaker": t.speaker} for t in turns],
        }  # fmt: skip
        with self.ws.lock:
            project = self.ws.project
            if project is None or project.document["id"] != params["project_id"]:
                return {"diarization_id": None, "reason": "El proyecto ya no está abierto."}
            self._save(data)
        ctx.progress(1.0, None)
        return {"diarization_id": data["id"], "speakers": len(data["speakers"]), "turns": len(turns)}

    # ---- Voces guardadas ---------------------------------------------------------------------------
    def save_voice(self, diar_id: str, speaker: int) -> dict:
        """Guarda la voz de un hablante del análisis con su nombre actual, para reconocerlo en adelante."""
        with self.ws.lock:
            data = self._load(diar_id)
            target = next((s for s in data["speakers"] if s["id"] == speaker), None)
            if target is None:
                raise VeditError("diarization.unknown_speaker", "Ese hablante no está en el análisis.")
            embedding = (data.get("prints") or {}).get(str(speaker))
            if not embedding:
                raise VeditError(
                    "voices.no_print",
                    "Este análisis no tiene la huella de esa voz (se hizo con una versión anterior o habla muy poco): "
                    "vuelve a separar los hablantes.",
                )
            if target["label"] == _default_label(speaker):
                raise VeditError("voices.unnamed", "Ponle un nombre al hablante antes de guardar su voz.")
            media = next((m for m in self.ws.require().document["media"] if m["id"] == data["media_id"]), None)
            source = {"diarization_id": diar_id, "media": Path(media["path"]).name if media else None}
        return self.voices.save(target["label"], embedding, source)

    def save_voice_from_captions(self, name: str, segments: list[dict]) -> dict:
        """Guarda la voz de `name` con el audio de los subtítulos que el usuario eligió como suyos (muestras seguras, sin
        depender de la separación automática). Si ya existe alguien con ese nombre, afina su huella."""
        if not segments:
            raise VeditError("voices.no_samples", "Elige al menos un subtítulo de esa persona.")
        if len(segments) > MAX_SAMPLE_SEGMENTS:
            raise VeditError("voices.too_many", f"Elige como mucho {MAX_SAMPLE_SEGMENTS} subtítulos.")
        model = self._model_dir()
        ranges: list[tuple[str, float, float]] = []
        with self.ws.lock:
            doc = self.ws.require().document
            sets = {s["id"]: s for s in doc.get("captions") or []}
            media = {m["id"]: m for m in doc["media"]}
            for item in segments:
                cset = sets.get(item.get("set_id"))
                seg = next((s for s in (cset or {}).get("segments", []) if s["id"] == item.get("segment_id")), None)
                if seg is None or not seg["words"]:
                    raise VeditError("captions.unknown_segment", "Uno de los subtítulos elegidos ya no existe.")
                path = media[cset["media_id"]]["path"]
                ranges.append((path, seg["words"][0]["start"] / F, seg["words"][-1]["end"] / F))
        chunks = [diarization.decode(Path(path), a, b - a) for path, a, b in ranges if b - a > 0.2]
        embedding, used = voiceprints.print_from_chunks(model, chunks)
        names = sorted({Path(p).name for p, _a, _b in ranges})
        voice = self.voices.save(
            name, embedding, {"captions": len(ranges), "seconds": used, "media": ", ".join(names)[:200]}
        )
        return {"voice": voice, "seconds": used, "voices": self.voices.listing()}

    def voice_listing(self) -> list[dict]:
        return self.voices.listing()

    def delete_voice(self, voice_id: str) -> None:
        self.voices.delete(voice_id)

    # ---- Etiquetas ---------------------------------------------------------------------------------
    def rename(self, diar_id: str, speaker: int, label: str) -> dict:
        label = label.strip()
        if not label or len(label) > 40:
            raise VeditError("diarization.bad_label", "El nombre debe tener entre 1 y 40 caracteres.")
        with self.ws.lock:
            data = self._load(diar_id)
            target = next((s for s in data["speakers"] if s["id"] == speaker), None)
            if target is None:
                raise VeditError("diarization.unknown_speaker", "Ese hablante no existe en el análisis.")
            if any(s["label"].lower() == label.lower() and s["id"] != speaker for s in data["speakers"]):
                raise VeditError("diarization.duplicate_label", "Ya hay otro hablante con ese nombre.")
            target["label"] = label
            self._save(data)
            return self._summary(data)

    @staticmethod
    def label_words(cset: dict, data: dict) -> tuple[dict, int, int]:
        """Copia del conjunto de subtítulos con el hablante de cada palabra (turno que contiene su punto medio, o el más
        cercano a menos de `NEAREST_S`). Devuelve (conjunto, palabras etiquetadas, palabras sin hablante)."""
        labels = {s["id"]: s["label"] for s in data["speakers"]}
        turns = data["turns"]
        new = copy.deepcopy(cset)
        tagged = missed = 0
        for seg in new["segments"]:
            for w in seg["words"]:
                mid = (w["start"] + w["end"]) / 2 / F
                best, dist = None, None
                for t in turns:
                    d = 0.0 if t["start"] <= mid <= t["end"] else min(abs(mid - t["start"]), abs(mid - t["end"]))
                    if dist is None or d < dist:
                        best, dist = t, d
                if best is not None and dist is not None and dist <= NEAREST_S:
                    w["speaker"] = labels[best["speaker"]]
                    tagged += 1
                else:
                    w.pop("speaker", None)
                    missed += 1
        return new, tagged, missed

    def apply(self, diar_id: str) -> dict:
        """Etiqueta con el nombre del hablante cada palabra de los subtítulos de ese medio (una operación deshacible)."""
        with self.ws.lock:
            data = self._load(diar_id)
            doc = self.ws.require().document
            cset = next((c for c in doc.get("captions") or [] if c["media_id"] == data["media_id"]), None)
            if cset is None:
                raise VeditError(
                    "diarization.no_captions",
                    "Ese medio no tiene subtítulos: genéralos primero y luego etiqueta a los hablantes.",
                )
            new, tagged, missed = self.label_words(cset, data)
            new = with_speaker_colors(new)  # cada hablante con un color de texto distinto (se cambia en «Hablantes»)
            if new == cset:
                raise VeditError("diarization.no_change", "Los subtítulos ya tienen esas etiquetas.")
            res = self.ws.edit({"op": "captions.set", "set": new, "label": "Etiquetar hablantes"})
        return {"tagged": tagged, "without_speaker": missed, "version": res["version"]}

    def clear(self, media_id: str) -> dict:
        with self.ws.lock:
            doc = self.ws.require().document
            cset = next((c for c in doc.get("captions") or [] if c["media_id"] == media_id), None)
            if cset is None:
                raise VeditError("diarization.no_captions", "Ese medio no tiene subtítulos.")
            new = copy.deepcopy(cset)
            for seg in new["segments"]:
                for w in seg["words"]:
                    w.pop("speaker", None)
            new.pop("speakers", None)
            if new == cset:
                raise VeditError("diarization.no_change", "Los subtítulos no tienen etiquetas de hablante.")
            return self.ws.edit({"op": "captions.set", "set": new, "label": "Quitar etiquetas de hablante"})
