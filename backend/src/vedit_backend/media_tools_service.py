"""Herramientas de medios de la Fase 10: estabilizar, detectar escenas e invertir un clip.

Las tres son trabajos en segundo plano (cancelables, con progreso) que analizan o generan archivos junto al proyecto con
FFmpeg. Estabilizar e invertir aplican su resultado como UNA operación deshacible al terminar; la detección de escenas
devuelve los cortes y la interfaz decide qué hacer con ellos (dividir el clip o guardarlos como secciones).
"""

from __future__ import annotations

import hashlib
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.media import tools
from vedit_engine.media.probe import fingerprint as file_fingerprint
from vedit_engine.media.probe import probe as probe_file
from vedit_engine.timeline.model import source_span, speed_of
from vedit_engine.timeline.ops import STABILIZE_DEFAULT_SMOOTHING
from vedit_engine.timeline.validate import STABILIZE_SMOOTHING

from .jobs.queue import JobContext, JobType

if TYPE_CHECKING:
    from .workspace import Workspace

F = tb.FLICKS_PER_SECOND
MARGIN = 2 * F  # se analiza/genera un poco más que el clip para poder alargarlo un poco después
SCENE_THRESHOLD = (1.0, 50.0)


def _safe_stem(path: str) -> str:
    return "".join(c if c.isalnum() or c in " ._-" else "_" for c in Path(path).stem).strip()[:60] or "video"


class MediaToolsService:
    def __init__(self, ws: Workspace):
        self.ws = ws

    def job_types(self) -> dict[str, JobType]:
        return {
            "media.stabilize": JobType(self._job_stabilize, retry=self._retry_stabilize),
            "media.scenes": JobType(self._job_scenes, retry=self._retry_scenes),
            "media.reverse": JobType(self._job_reverse, retry=self._retry_reverse),
        }

    # ---- Reintentar (etapa 1 del plan A–H) ---------------------------------------------------------
    # Se vuelve a pedir por `start_*`, que recalcula el tramo con el clip tal como está ahora. Los archivos intermedios
    # se escriben como «.parcial» y se renombran al terminar, así que un intento fallido no deja nada que se reutilice.
    def _retry_stabilize(self, job: dict) -> dict:
        p = job["params"]
        self.ws.check_clip_media_unchanged(p["clip_id"])
        return self.start_stabilize(p["clip_id"], p["smoothing"])

    def _retry_scenes(self, job: dict) -> dict:
        p = job["params"]
        self.ws.check_clip_media_unchanged(p["clip_id"])
        return self.start_scenes(p["clip_id"], p["threshold"])

    def _retry_reverse(self, job: dict) -> dict:
        """`start_reverse` sobre un clip YA invertido lo devolvería al original al momento: eso no es reintentar."""
        clip_id = job["params"]["clip_id"]
        self.ws.check_clip_media_unchanged(clip_id)
        with self.ws.lock:
            _t, _clip, media = self._video_clip(clip_id, "invertir")
            if media.get("reversed_from"):
                raise VeditError("job.retry_stale", "Ese clip ya está invertido: no hay nada que reintentar.")
        return self.start_reverse(clip_id)["job"]

    # ---- Localización -----------------------------------------------------------------------------
    def _video_clip(self, clip_id: str, what: str) -> tuple[dict, dict, dict]:
        doc = self.ws.require().document
        media = {m["id"]: m for m in doc["media"]}
        for track in doc["timeline"]["tracks"]:
            for clip in track["clips"]:
                if clip["id"] != clip_id:
                    continue
                m = media.get(clip.get("media_id"))
                if track["kind"] != "video" or m is None or m["kind"] != "video":
                    raise VeditError("tools.not_video", f"Solo se puede {what} un clip de vídeo.")
                if speed_of(clip) == 0:
                    raise VeditError("tools.freeze", f"Un fotograma congelado no se puede {what}.")
                if not Path(m["path"]).is_file():
                    raise VeditError("media.offline", "No se encuentra el archivo original.", m["path"])
                return track, clip, m
        raise VeditError("timeline.unknown_clip", "Ese clip no existe.", clip_id)

    @staticmethod
    def _range(clip: dict, media: dict) -> tuple[int, int]:
        """Tramo del medio que cubre el clip, con un margen a cada lado (sin salirse del medio)."""
        start = clip["source_in"]
        end = start + source_span(clip)
        return max(0, start - MARGIN), min(media.get("duration") or end, end + MARGIN)

    def _folder(self, name: str) -> Path:
        return self.ws.require().path.parent / name

    def _submit(self, kind: str, params: dict, label: str) -> dict:
        doc = self.ws.require().document
        return self.ws.queue.submit(kind, params, project_id=doc["id"], resources={"cpu_heavy": 1}, label=label)

    def _still_open(self, project_id: str) -> bool:
        project = self.ws.project
        return project is not None and project.document["id"] == project_id

    # ---- Estabilizar -------------------------------------------------------------------------------
    def start_stabilize(self, clip_id: str, smoothing: int = STABILIZE_DEFAULT_SMOOTHING) -> dict:
        lo, hi = STABILIZE_SMOOTHING
        if not lo <= smoothing <= hi:
            raise VeditError("stabilize.bad_smoothing", f"La intensidad debe estar entre {lo} y {hi}.")
        with self.ws.lock:
            _t, clip, media = self._video_clip(clip_id, "estabilizar")
            start, end = self._range(clip, media)
            trf = self._folder("estabilizacion") / f"{_safe_stem(media['path'])} {media['fingerprint'][:8]} {start}-{end}.trf"
            params = {
                "project_id": self.ws.require().document["id"], "clip_id": clip_id, "path": media["path"],
                "from": start, "to": end, "trf": str(trf), "smoothing": smoothing,
            }  # fmt: skip
            return self._submit("media.stabilize", params, f"Estabilizar {Path(media['path']).name}")

    def _job_stabilize(self, ctx: JobContext, params: dict) -> dict:
        trf = Path(params["trf"])
        cached = trf.is_file() and trf.stat().st_size > 0
        if not cached:
            ctx.progress(0.01, "Analizando el movimiento de la cámara…")
            partial = trf.with_suffix(".parcial.trf")
            tools.stabilize_detect(
                Path(params["path"]), params["from"], params["to"] - params["from"], partial,
                lambda f: ctx.progress(0.02 + 0.95 * f, "Analizando el movimiento de la cámara…"), ctx.on_process,
            )  # fmt: skip
            partial.replace(trf)
        ctx.check()
        with self.ws.lock:
            if not self._still_open(params["project_id"]):
                return {"applied": False, "reason": "El proyecto ya no está abierto."}
            res = self.ws.edit({
                "op": "clip.stabilize", "clip_id": params["clip_id"], "file": str(trf), "from": params["from"],
                "to": params["to"], "smoothing": params["smoothing"],
            })  # fmt: skip
        ctx.progress(1.0, None)
        return {"applied": True, "cached": cached, "version": res["version"]}

    # ---- Detectar escenas --------------------------------------------------------------------------
    def start_scenes(self, clip_id: str, threshold: float = 10.0) -> dict:
        lo, hi = SCENE_THRESHOLD
        if not lo <= threshold <= hi:
            raise VeditError("scenes.bad_threshold", f"La sensibilidad debe estar entre {lo:g} y {hi:g}.")
        with self.ws.lock:
            _t, clip, media = self._video_clip(clip_id, "analizar")
            params = {
                "project_id": self.ws.require().document["id"], "clip_id": clip_id, "media_id": media["id"],
                "path": media["path"], "from": clip["source_in"], "to": clip["source_in"] + source_span(clip),
                "threshold": threshold,
            }  # fmt: skip
            return self._submit("media.scenes", params, f"Detectar escenas en {Path(media['path']).name}")

    def _job_scenes(self, ctx: JobContext, params: dict) -> dict:
        ctx.progress(0.05, "Buscando los cambios de escena…")
        cuts = tools.detect_scenes(
            Path(params["path"]), params["from"], params["to"] - params["from"], params["threshold"],
            on_process=ctx.on_process,
        )  # fmt: skip
        ctx.check()
        result: dict = {"clip_id": params["clip_id"], "media_id": params["media_id"], "cuts": []}
        with self.ws.lock:
            clip = None
            if self._still_open(params["project_id"]):
                tracks = self.ws.require().document["timeline"]["tracks"]
                clip = next((c for t in tracks for c in t["clips"] if c["id"] == params["clip_id"]), None)
        speed = speed_of(clip) if clip else Fraction(1)
        for cut in cuts:
            item = {"media_time": cut["time"], "score": round(cut["score"], 2)}
            if clip and speed and clip["source_in"] < cut["time"] < clip["source_in"] + source_span(clip):
                item["time"] = clip["timeline_start"] + int(Fraction(cut["time"] - clip["source_in"]) / speed)
            result["cuts"].append(item)
        # Escenas como tramos del medio, listas para guardarlas como secciones.
        bounds = [params["from"], *(c["time"] for c in cuts), params["to"]]
        result["scenes"] = [
            {"start": a, "end": b, "name": f"Escena {i + 1}"} for i, (a, b) in enumerate(zip(bounds, bounds[1:], strict=False))
        ]
        ctx.progress(1.0, None)
        return result

    # ---- Reproducción inversa ----------------------------------------------------------------------
    def start_reverse(self, clip_id: str) -> dict:
        """Invierte el clip. Si ya está invertido, vuelve al original al momento (sin trabajo)."""
        with self.ws.lock:
            _t, clip, media = self._video_clip(clip_id, "invertir")
            if media.get("reversed_from"):
                return {"applied": True, **self.ws.edit({"op": "clip.reverse", "clip_id": clip_id})}
            if clip.get("link"):
                raise VeditError(
                    "tools.linked", "Este clip está vinculado a su audio: desvincúlalo para invertirlo."
                )
            start, end = self._range(clip, media)
            key = hashlib.sha256(f"{media['fingerprint']}|{start}|{end}".encode()).hexdigest()[:12]
            out = self._folder("invertidos") / f"{_safe_stem(media['path'])} (inverso) {key[:8]}.mp4"
            video = (media.get("probe") or {}).get("video") or {}
            fps = video.get("fps") or {"num": 30, "den": 1}
            encoder = "h264_nvenc" if "nvenc" in self.ws._encoder_choice() else "libx264"
            params = {
                "project_id": self.ws.require().document["id"], "clip_id": clip_id, "media_id": media["id"],
                "path": media["path"], "from": start, "to": end, "out": str(out), "id": f"rv-{key}",
                "width": video.get("width") or 1920, "height": video.get("height") or 1080, "fps": fps,
                "has_audio": bool((media.get("probe") or {}).get("audio")), "encoder": encoder,
            }  # fmt: skip
            job = self._submit("media.reverse", params, f"Invertir {Path(media['path']).name}")
            return {"applied": False, "job": job}

    def _job_reverse(self, ctx: JobContext, params: dict) -> dict:
        out = Path(params["out"])
        cached = out.is_file() and out.stat().st_size > 0
        if not cached:
            partial = out.with_name(out.stem + ".parcial.mp4")
            work = self.ws.temp_dir / f"reverse-{params['id']}"
            ctx.progress(0.01, "Invirtiendo el vídeo…")
            tools.reverse_media(
                Path(params["path"]), params["from"], params["to"] - params["from"], partial, work,
                width=params["width"], height=params["height"],
                fps=Fraction(params["fps"]["num"], params["fps"]["den"]), has_audio=params["has_audio"],
                encoder=params["encoder"], progress=lambda f: ctx.progress(0.02 + 0.95 * f, "Invirtiendo el vídeo…"),
                on_process=ctx.on_process,
            )  # fmt: skip
            partial.replace(out)
            try:
                work.rmdir()
            except OSError:
                pass
        ctx.check()
        info = probe_file(out)
        if not info.get("duration") or abs(info["duration"] - (params["to"] - params["from"])) > F // 10:
            out.unlink(missing_ok=True)
            raise VeditError("reverse.failed", "El vídeo invertido no tiene la duración esperada.")
        entry = {
            "id": params["id"], "path": str(out), "kind": "video", "fingerprint": file_fingerprint(out),
            "duration": info["duration"], "probe": info, "origin": "user", "reversed_from": params["media_id"],
            "reversed_range": {"from": params["from"], "to": params["to"]},
        }  # fmt: skip
        with self.ws.lock:
            if not self._still_open(params["project_id"]):
                return {"applied": False, "reason": "El proyecto ya no está abierto."}
            res = self.ws.edit({"op": "clip.reverse", "clip_id": params["clip_id"], "derived": entry})
            self.ws._schedule_derived(entry)  # miniaturas, forma de onda y proxy para la vista previa
        ctx.progress(1.0, None)
        return {"applied": True, "cached": cached, "version": res["version"]}


__all__ = ["MediaToolsService"]
