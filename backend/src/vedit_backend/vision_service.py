"""Servicio de visión (Fase 9): seguimiento de movimiento de un objeto en un clip y su aplicación al montaje.

Seguir es un trabajo de la cola (lee los fotogramas con FFmpeg y los pasa por OpenCV); el resultado se guarda junto al proyecto
(`tracks/<id>.json`) y aplicarlo es UNA operación deshacible de la línea de tiempo (keyframes de posición o de foco de zoom).
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_ai import vision
from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine import reframe, tracking
from vedit_engine.mosaic import mosaic_from_faces
from vedit_engine.timeline import Grid
from vedit_engine.timeline.model import speed_of

from .jobs.queue import JobContext, JobType

if TYPE_CHECKING:
    from .workspace import Workspace

F = tb.FLICKS_PER_SECOND


class VisionService:
    def __init__(self, ws: Workspace):
        self.ws = ws

    def job_types(self) -> dict[str, JobType]:
        # El seguimiento no se reintenta desde Tareas: el recuadro se dibujó sobre un fotograma concreto y, si el clip se
        # movió o recortó, ese instante ya no es el mismo objeto. Se relanza desde el inspector.
        return {
            "vision.track": JobType(self._job_track),
            "vision.faces": JobType(self._job_faces, retry=self._retry_faces),
        }

    def _retry_faces(self, job: dict) -> dict:
        """`start_faces` recalcula todo con el clip tal como está ahora; el resultado se guarda aparte."""
        clip_id = job["params"]["clip_id"]
        self.ws.check_clip_media_unchanged(clip_id)
        return self.start_faces(clip_id)

    # ---- Almacén -----------------------------------------------------------------------------------
    def _dir(self) -> Path:
        d = self.ws.require().path.parent / "tracks"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _file(self, track_id: str) -> Path:
        if not track_id.isalnum():
            raise VeditError("tracking.unknown", "Ese seguimiento no existe.")
        return self._dir() / f"{track_id}.json"

    def _load(self, track_id: str) -> dict:
        path = self._file(track_id)
        if not path.is_file():
            raise VeditError("tracking.unknown", "Ese seguimiento no existe.")
        return json.loads(path.read_text(encoding="utf-8"))

    def tracks(self) -> list[dict]:
        with self.ws.lock:
            out = []
            for f in sorted(self._dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                out.append(self._summary(data))
            return out

    @staticmethod
    def _summary(t: dict) -> dict:
        return {k: v for k, v in t.items() if k != "samples"} | {"frames": len(t["samples"])}

    def get(self, track_id: str, full: bool = False) -> dict:
        with self.ws.lock:
            data = self._load(track_id)
            return data if full else self._summary(data)

    def delete(self, track_id: str) -> None:
        with self.ws.lock:
            self._file(track_id).unlink(missing_ok=True)

    # ---- Seguir ------------------------------------------------------------------------------------
    def start_track(self, clip_id: str, box: dict, time_flicks: int, algorithm: str = "csrt") -> dict:
        """Encola el seguimiento del objeto que hay en `box` (x, y, w, h como fracción de la imagen) en el fotograma
        `time_flicks` (línea de tiempo) del clip, hacia delante hasta el final del clip."""
        if algorithm not in vision.ALGORITHMS:
            raise VeditError("tracking.bad_algorithm", "El seguidor debe ser «csrt» (preciso) o «kcf» (rápido).")
        try:
            rect = (float(box["x"]), float(box["y"]), float(box["w"]), float(box["h"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise VeditError("tracking.bad_box", "El cuadro debe ser {x, y, w, h} (fracciones de la imagen).") from exc
        with self.ws.lock:
            project = self.ws.require()
            doc = project.document
            clip = next((c for t in doc["timeline"]["tracks"] for c in t["clips"] if c["id"] == clip_id), None)
            if clip is None:
                raise VeditError("tracking.unknown_clip", "Ese clip no existe.")
            media = next((m for m in doc["media"] if m["id"] == clip.get("media_id")), None)
            if media is None or media["kind"] != "video":
                raise VeditError("tracking.not_video", "Solo se puede seguir un objeto en un clip de video.")
            speed = speed_of(clip)
            if speed == 0:
                raise VeditError("tracking.frozen", "Un fotograma congelado no se mueve: no hay nada que seguir.")
            if not Path(media["path"]).is_file():
                raise VeditError("media.offline", "No se encuentra el archivo original.", media["path"])
            grid = Grid.of(doc)
            if not clip["timeline_start"] <= time_flicks < clip["timeline_start"] + clip["duration"]:
                raise VeditError("tracking.bad_time", "El fotograma elegido debe estar dentro del clip.")
            k0 = (time_flicks - clip["timeline_start"]) // grid.frame
            remaining = clip["duration"] - k0 * grid.frame
            video = (media.get("probe") or {}).get("video") or {}
            w, h = video.get("width") or 16, video.get("height") or 9
            if video.get("rotation") in (90, 270):
                w, h = h, w
            fps = Fraction(doc["settings"]["fps"]["num"], doc["settings"]["fps"]["den"])
            params = {
                "project_id": doc["id"], "project_version": project.version, "clip_id": clip_id, "media_id": media["id"],
                "path": media["path"], "fingerprint": media["fingerprint"], "box": list(rect), "algorithm": algorithm,
                "t0": clip["timeline_start"] + k0 * grid.frame, "k0": k0, "frames": max(1, remaining // grid.frame),
                "src_start_s": (clip["source_in"] + int(k0 * grid.frame * speed)) / F,
                "src_span_s": int(remaining * speed) / F, "speed": [speed.numerator, speed.denominator],
                "fps": [fps.numerator, fps.denominator], "size": list(vision.analysis_size(w, h)),
            }  # fmt: skip
            name = Path(media["path"]).name
            return self.ws.queue.submit(
                "vision.track",
                params,
                project_id=doc["id"],
                resources={"cpu_heavy": 1},
                label=f"Seguir un objeto en {name}",
            )

    def _job_track(self, ctx: JobContext, params: dict) -> dict:
        t0 = time.perf_counter()
        path = self.ws._check_source(params)
        speed = Fraction(*params["speed"])
        fps = Fraction(*params["fps"])
        size = tuple(params["size"])
        ctx.progress(0.02, "Leyendo los fotogramas…")
        frames = vision.read_frames(path, params["src_start_s"], params["src_span_s"], speed, fps, size, ctx.on_process)
        result = vision.track(frames, tuple(params["box"]), params["frames"], params["algorithm"], ctx.progress)
        ctx.check()
        data = {
            "id": uuid.uuid4().hex[:12], "clip_id": params["clip_id"], "media_id": params["media_id"],
            "created_at": datetime.now(UTC).isoformat(), "project_version": params["project_version"],
            "t0": params["t0"], "fps": {"num": fps.numerator, "den": fps.denominator}, "algorithm": result.algorithm,
            "box0": params["box"], "size": list(result.size), "lost_at": result.lost_at, "notes": result.notes,
            "seconds": round(time.perf_counter() - t0, 2),
            "samples": [[round(s.cx, 5), round(s.cy, 5), round(s.w, 5), round(s.h, 5), s.ok] for s in result.samples],
        }  # fmt: skip
        with self.ws.lock:
            project = self.ws.project
            if project is None or project.document["id"] != params["project_id"]:
                return {"track_id": None, "reason": "El proyecto ya no está abierto."}
            self._file(data["id"]).write_text(json.dumps(data), encoding="utf-8")
        ctx.progress(1.0, None)
        return {
            "track_id": data["id"],
            "frames": len(data["samples"]),
            "lost_at": result.lost_at,
            "notes": result.notes,
        }

    # ---- Caras (YuNet) -----------------------------------------------------------------------------
    def _faces_dir(self) -> Path:
        d = self.ws.require().path.parent / "faces"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _faces_file(self, faces_id: str) -> Path:
        if not faces_id.isalnum():
            raise VeditError("faces.unknown", "Ese análisis de caras no existe.")
        return self._faces_dir() / f"{faces_id}.json"

    def _faces_load(self, faces_id: str) -> dict:
        path = self._faces_file(faces_id)
        if not path.is_file():
            raise VeditError("faces.unknown", "Ese análisis de caras no existe.")
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _faces_summary(d: dict) -> dict:
        people = [{k: v for k, v in p.items() if k != "samples"} for p in d["people"]]
        return {k: v for k, v in d.items() if k != "people"} | {"people": people}

    def faces_list(self) -> list[dict]:
        with self.ws.lock:
            out = []
            for f in sorted(self._faces_dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                try:
                    out.append(self._faces_summary(json.loads(f.read_text(encoding="utf-8"))))
                except (OSError, ValueError):
                    continue
            return out

    def faces_get(self, faces_id: str, full: bool = False) -> dict:
        with self.ws.lock:
            data = self._faces_load(faces_id)
            return data if full else self._faces_summary(data)

    def faces_delete(self, faces_id: str) -> None:
        with self.ws.lock:
            self._faces_file(faces_id).unlink(missing_ok=True)

    def _yunet(self) -> Path:
        models = self.ws.speech.models
        if not models.installed_ids("vision"):
            raise VeditError(
                "models.not_installed",
                "Falta el modelo de caras YuNet (0,22 MB, licencia MIT). Descárgalo desde el panel de modelos.",
            )
        mid = models.installed_ids("vision")[0]
        return models.installed_file(mid, ".onnx")  # el de la versión instalada, no el del catálogo

    def start_faces(self, clip_id: str) -> dict:
        """Encola la detección de caras en todo el clip (a `SAMPLE_FPS` muestras por segundo de la línea de tiempo)."""
        model = self._yunet()
        with self.ws.lock:
            project = self.ws.require()
            doc = project.document
            clip = next((c for t in doc["timeline"]["tracks"] for c in t["clips"] if c["id"] == clip_id), None)
            if clip is None:
                raise VeditError("faces.unknown_clip", "Ese clip no existe.")
            media = next((m for m in doc["media"] if m["id"] == clip.get("media_id")), None)
            if media is None or media["kind"] != "video":
                raise VeditError("faces.not_video", "Solo se pueden buscar caras en un clip de video.")
            speed = speed_of(clip)
            if speed == 0:
                raise VeditError("faces.frozen", "Un fotograma congelado no se mueve: no hay nada que reencuadrar.")
            if not Path(media["path"]).is_file():
                raise VeditError("media.offline", "No se encuentra el archivo original.", media["path"])
            video = (media.get("probe") or {}).get("video") or {}
            w, h = video.get("width") or 16, video.get("height") or 9
            if video.get("rotation") in (90, 270):
                w, h = h, w
            fps = Fraction(vision.faces.SAMPLE_FPS)
            frames = max(1, int(Fraction(clip["duration"]) * fps / F))
            params = {
                "project_id": doc["id"], "clip_id": clip_id, "media_id": media["id"], "path": media["path"],
                "fingerprint": media["fingerprint"], "model": str(model), "t0": clip["timeline_start"],
                "frames": frames, "src_start_s": clip["source_in"] / F, "src_span_s": int(clip["duration"] * speed) / F,
                "speed": [speed.numerator, speed.denominator], "fps": [fps.numerator, fps.denominator],
                "size": list(vision.faces.analysis_size(w, h)),
            }  # fmt: skip
            return self.ws.queue.submit(
                "vision.faces",
                params,
                project_id=doc["id"],
                resources={"cpu_heavy": 1},
                label=f"Buscar caras en {Path(media['path']).name}",
            )

    def _job_faces(self, ctx: JobContext, params: dict) -> dict:
        t0 = time.perf_counter()
        path = self.ws._check_source(params)
        speed = Fraction(*params["speed"])
        fps = Fraction(*params["fps"])
        ctx.progress(0.02, "Leyendo los fotogramas…")
        frames = vision.read_frames(
            path, params["src_start_s"], params["src_span_s"], speed, fps, tuple(params["size"]), ctx.on_process, "up"
        )
        result = vision.faces.find_faces(frames, Path(params["model"]), params["frames"], ctx.progress, ctx.check)
        ctx.check()
        people = []
        for i, p in enumerate(result.people):
            people.append(
                {
                    "index": i, "seen": p.seen, "presence": round(p.seen / result.total, 3),
                    "mean_size": round(sum(f.h for f in p.samples if f) / p.seen, 4),
                    "mean_x": round(sum(f.cx for f in p.samples if f) / p.seen, 4),
                    "samples": [[round(f.cx, 5), round(f.cy, 5), round(f.w, 5), round(f.h, 5)] if f else None for f in p.samples],
                }
            )  # fmt: skip
        data = {
            "id": uuid.uuid4().hex[:12], "clip_id": params["clip_id"], "media_id": params["media_id"],
            "created_at": datetime.now(UTC).isoformat(), "t0": params["t0"],
            "fps": {"num": fps.numerator, "den": fps.denominator}, "size": list(result.size), "frames": result.total,
            "notes": result.notes, "seconds": round(time.perf_counter() - t0, 2), "people": people,
        }  # fmt: skip
        with self.ws.lock:
            project = self.ws.project
            if project is None or project.document["id"] != params["project_id"]:
                return {"faces_id": None, "reason": "El proyecto ya no está abierto."}
            self._faces_file(data["id"]).write_text(json.dumps(data), encoding="utf-8")
        ctx.progress(1.0, None)
        return {"faces_id": data["id"], "people": len(people), "frames": result.total, "notes": result.notes}

    def reframe(self, faces_id: str, person: int = 0, smooth_s: float = 1.0, zoom: float | None = None) -> dict:
        with self.ws.lock:
            data = self._faces_load(faces_id)
            edits = reframe.reframe_edits(self.ws.require().document, data, person, smooth_s, zoom)
            result = self.ws.edit_batch(edits, "Reencuadrar sobre la cara")
        return {
            **result,
            "keyframes": {e["param"]: len(e["points"]) for e in edits if e["op"] == "clip.automation.set"},
        }

    def mosaic(self, faces_id: str, people: list[int] | None = None) -> dict:
        """Mosaico sobre las caras (todas o las elegidas) del clip analizado, como un paso deshacible. Las cajas se guardan
        en tiempo del medio: recortar o dividir el clip después no las descoloca."""
        with self.ws.lock:
            data = self._faces_load(faces_id)
            doc = self.ws.require().document
            clip = next((c for t in doc["timeline"]["tracks"] for c in t["clips"] if c["id"] == data["clip_id"]), None)
            if clip is None:
                raise VeditError("faces.unknown_clip", "El clip analizado ya no está en la línea de tiempo.")
            value = mosaic_from_faces(data, clip, people)
            result = self.ws.edit({"op": "clip.update", "clip_ids": [clip["id"]], "params": {"face_mosaic": value}})
        return {**result, "boxes": len(value["boxes"])}

    # ---- Aplicar -----------------------------------------------------------------------------------
    def apply(
        self, track_id: str, mode: str, target_id: str | None = None, smooth: int = 5, zoom: float = 1.6,
        offset: tuple[float, float] = (0.0, 0.0),
    ) -> dict:  # fmt: skip
        with self.ws.lock:
            data = self._load(track_id)
            edits = tracking.follow_edits(self.ws.require().document, data, mode, target_id, smooth, zoom, offset)
            label = "Pegar un gráfico al objeto" if mode == "graphic" else "Seguir al objeto con el zoom"
            result = self.ws.edit_batch(edits, label)
        return {
            **result,
            "keyframes": {e["param"]: len(e["points"]) for e in edits if e["op"] == "clip.automation.set"},
        }
