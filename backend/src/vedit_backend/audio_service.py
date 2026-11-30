"""Servicio de audio (Fase 5): medidores, reducción de ruido con comparación A/B y ducking automático de la música.

Las acciones que cambian el proyecto pasan por `Workspace.edit`: son operaciones deshacibles como cualquier otra.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_ai import denoise as dfn
from vedit_ai.audio import speech_spans
from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.audio import analysis, beats, ducking, sync
from vedit_engine.audio.filters import clip_chain
from vedit_engine.media import ffmpeg
from vedit_engine.media.probe import fingerprint as file_fingerprint
from vedit_engine.media.probe import probe as probe_file
from vedit_engine.timeline.model import Grid, source_span, speed_of

from .jobs.queue import JobContext, JobType

if TYPE_CHECKING:
    from .workspace import Workspace

F = tb.FLICKS_PER_SECOND
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
AB_SECONDS = 8.0
VOICE_TRACKS = ("voice", "video")


class AudioService:
    def __init__(self, ws: Workspace):
        self.ws = ws
        self.cache_dir = ws.data_dir / "cache" / "audio"

    def job_types(self) -> dict[str, JobType]:
        return {"audio.denoise_model": JobType(self._job_denoise_model)}

    # ---- Localización -----------------------------------------------------------------------------
    def _find(self, doc: dict, clip_id: str) -> tuple[dict, dict, dict]:
        media = {m["id"]: m for m in doc["media"]}
        for track in doc["timeline"]["tracks"]:
            for clip in track["clips"]:
                if clip["id"] == clip_id:
                    m = media.get(clip.get("media_id"))
                    if m is None or m["kind"] == "image" or not (m.get("probe") or {}).get("audio"):
                        raise VeditError("audio.no_audio", "Ese clip no tiene audio.")
                    if not Path(m["path"]).is_file():
                        raise VeditError("media.offline", "No se encuentra el archivo original.", m["path"])
                    return track, clip, m
        raise VeditError("timeline.unknown_clip", "Ese clip no existe.", clip_id)

    @staticmethod
    def _window(clip: dict) -> tuple[float, float]:
        """Tramo del medio (segundos) que usa el clip."""
        return clip.get("source_in", 0) / F, source_span(clip) / F

    # ---- Medidores ----------------------------------------------------------------------------------
    def analyze_clip(self, clip_id: str) -> dict:
        with self.ws.lock:
            _t, clip, media = self._find(self.ws.require().document, clip_id)
            start, dur = self._window(clip)
        report = analysis.analyze(Path(media["path"]), start_s=start, duration_s=max(dur, 0.05))
        report["clip_id"] = clip_id
        return report

    def analyze_project(self) -> dict:
        """Medidores de todo el montaje: mezcla de audio completa con volúmenes, procesamiento y keyframes aplicados."""
        # Se mide el resultado real renderizando solo el audio a un archivo temporal con el mismo plan de exportación.
        from vedit_engine.render import ExportSettings, build_plan

        with self.ws.lock:
            doc = json.loads(json.dumps(self.ws.require().document))
        settings = ExportSettings(width=320, height=240, fps=None, encoder="libx264", quality="low", fit="contain")
        doc, _ = self.ws.resolve_nested(doc, settings)  # clips compuestos: su sonido sale de sus intermedios
        plan = build_plan(doc, settings)
        if not plan.has_audio:
            raise VeditError("audio.no_audio", "El montaje no tiene audio.")
        out = self._render_mix(plan)
        try:
            report = analysis.analyze(out)
        finally:
            out.unlink(missing_ok=True)
        report["scope"] = "montaje"
        return report

    def _render_mix(self, plan) -> Path:
        """Mezcla de audio del plan en un WAV temporal (para medirlo)."""
        self.ws.temp_dir.mkdir(parents=True, exist_ok=True)
        import os
        import tempfile

        aux: list[Path] = []
        for data in plan.aux_files:
            fd, name = tempfile.mkstemp(suffix=".f32", dir=self.ws.temp_dir)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            aux.append(Path(name))
        run_plan = plan.with_aux(aux) if aux else plan
        fd, script_name = tempfile.mkstemp(suffix=".txt", dir=self.ws.temp_dir)
        script = Path(script_name)
        script.write_text(run_plan.audio_graph + ";[amix]anull[aout]", encoding="utf-8")
        os.close(fd)
        fd2, wav_name = tempfile.mkstemp(suffix=".wav", dir=self.ws.temp_dir)
        os.close(fd2)
        wav = Path(wav_name)
        args = []
        for part in run_plan.inputs:
            args += part
        cmd = [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", *args, "-vn", "-/filter_complex", str(script),
               "-map", "[aout]", "-t", f"{plan.duration_flicks / F:.6f}", str(wav)]  # fmt: skip
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW
            )
            if proc.returncode != 0:
                raise VeditError("audio.render_failed", "No se pudo mezclar el audio del montaje.", proc.stderr[-300:])
        finally:
            script.unlink(missing_ok=True)
            for p in aux:
                p.unlink(missing_ok=True)
        return wav

    # ---- Reducción de ruido -------------------------------------------------------------------------
    def denoise(self, clip_ids: list[str], amount_db: float) -> dict:
        """Activa la reducción de ruido en los clips midiendo antes su ruido de fondo real."""
        if not clip_ids:
            raise VeditError("audio.nothing_selected", "Elige al menos un clip.")
        floors = []
        with self.ws.lock:
            doc = self.ws.require().document
            targets = [self._find(doc, cid) for cid in clip_ids]
        for _track, clip, media in targets:
            start, dur = self._window(clip)
            samples = analysis.decode_pcm(Path(media["path"]), start_s=start, duration_s=min(dur, 60.0))
            floors.append(analysis.noise_floor_db(samples))
        floor = max(-80.0, min(-20.0, sorted(floors)[len(floors) // 2]))
        params = (
            {"denoise_db": amount_db, "denoise_floor_db": round(floor, 1)}
            if amount_db
            else {"denoise_db": None, "denoise_floor_db": None}
        )
        res = self.ws.edit({"op": "clip.update", "clip_ids": clip_ids, "params": params})
        return {"noise_floor_db": round(floor, 1), "version": res["version"], "amount_db": amount_db}

    # ---- Reducción de ruido por modelo (DeepFilterNet3) ------------------------------------------
    def _dfn(self) -> tuple[str, Path] | None:
        """(id, ejecutable) del modelo de ruido utilizable, o None. Nunca lanza, porque también lo consulta el panel de
        audio para saber si mostrar «Descargar»; el porqué de un None lo da `_dfn_error()`."""
        models = self.ws.speech.models
        for mid in models.installed_ids("denoise"):
            try:
                exe = models.installed_file(mid, ".exe")  # el de la versión instalada, no el del catálogo
            except VeditError:
                continue  # su marca no lista ningún .exe: lo explica _dfn_error()
            if exe.is_file():
                return mid, exe
        return None

    def _dfn_error(self) -> VeditError:
        """Error preciso cuando `_dfn()` no encuentra nada: no instalado, instalación incompleta, marca inválida o
        ejecutable ausente (etapa 9). Si no hay ningún modelo de ruido descargado, el mensaje de siempre."""
        models = self.ws.speech.models
        for mid in models.ids("denoise"):
            if models.status(mid)["state"] != "not_installed":
                return models.unusable_error(mid, "el ejecutable (.exe)")
        return VeditError(
            "models.not_installed",
            "Falta el modelo de ruido DeepFilterNet3 (25,7 MB, licencia MIT o Apache-2.0). Descárgalo desde el panel de modelos.",
        )

    def denoise_model_info(self) -> dict:
        models = self.ws.speech.models
        catalog = [m for m in models.list() if m["kind"] == "denoise"]
        found = self._dfn()
        return {
            "installed": found is not None,
            "model_id": found[0] if found else (catalog[0]["id"] if catalog else None),
            "default_strength_db": dfn.DEFAULT_ATTEN_DB,
            "min_strength_db": dfn.MIN_ATTEN_DB,
            "max_strength_db": dfn.MAX_ATTEN_DB,
        }

    def _derived_file(self, media: dict, atten_db: int) -> Path:
        d = self.ws.require().path.parent / "denoised"
        stem = (
            "".join(c if c.isalnum() or c in " ._-" else "_" for c in Path(media["path"]).stem).strip()[:60] or "audio"
        )
        return d / f"{stem} (limpio {atten_db} dB) {media['fingerprint'][:8]}.wav"

    def start_denoise_model(self, clip_ids: list[str], atten_db: int = dfn.DEFAULT_ATTEN_DB) -> dict:
        """Encola la limpieza del audio de los medios de esos clips con DeepFilterNet3 y, al terminar, la aplica como UNA
        operación deshacible (los clips pasan a usar el audio limpio; el original no se toca)."""
        if not clip_ids:
            raise VeditError("audio.nothing_selected", "Elige al menos un clip.")
        if not dfn.MIN_ATTEN_DB <= atten_db <= dfn.MAX_ATTEN_DB:
            raise VeditError(
                "denoise.bad_strength",
                f"El límite de atenuación debe estar entre {dfn.MIN_ATTEN_DB} y {dfn.MAX_ATTEN_DB} dB.",
            )
        found = self._dfn()
        if found is None:
            raise self._dfn_error()
        with self.ws.lock:
            project = self.ws.require()
            doc = project.document
            targets: dict[str, dict] = {}
            for cid in clip_ids:
                _t, clip, media = self._find(doc, cid)
                if media.get("denoised_from"):
                    raise VeditError("denoise.already_clean", "Ese clip ya usa un audio limpio generado por el modelo.")
                targets.setdefault(
                    media["id"],
                    {
                        "id": media["id"], "path": media["path"], "fingerprint": media["fingerprint"],
                        "channels": ((media.get("probe") or {}).get("audio") or {}).get("channels") or 2,
                        "duration": media.get("duration") or 0, "dst": str(self._derived_file(media, atten_db)),
                    },
                )  # fmt: skip
            params = {
                "project_id": doc["id"], "project_version": project.version, "clip_ids": list(clip_ids),
                "media": list(targets.values()), "atten_db": atten_db, "exe": str(found[1]), "model_id": found[0],
            }  # fmt: skip
            names = ", ".join(sorted(Path(t["path"]).name for t in targets.values()))
            return self.ws.queue.submit(
                "audio.denoise_model", params, project_id=doc["id"], resources={"cpu_heavy": 1},
                label=f"Limpiar el audio de {names}",
            )  # fmt: skip

    def _job_denoise_model(self, ctx: JobContext, params: dict) -> dict:
        import time

        exe = Path(params["exe"])
        media = params["media"]
        derived: dict[str, dict] = {}
        timings = []
        for i, item in enumerate(media):
            ctx.check()
            src = Path(item["path"])
            if not src.is_file():
                raise VeditError("media.offline", "No se encuentra el archivo original.", str(src))
            dst = Path(item["dst"])
            cached = dst.is_file() and dst.stat().st_size > 44
            t0 = time.perf_counter()
            if not cached:
                lo, hi = i / len(media), (i + 1) / len(media)
                dfn.denoise_media(
                    exe, src, dst, item["channels"], params["atten_db"], ctx.on_process, ctx.check,
                    lambda f, lo=lo, hi=hi: ctx.progress(0.02 + 0.93 * (lo + (hi - lo) * f), "Limpiando el audio…"),
                    tmp_dir=self.ws.temp_dir,
                )  # fmt: skip
            timings.append({"media": src.name, "seconds": round(time.perf_counter() - t0, 2), "cached": cached})
            info = probe_file(dst)
            derived[item["id"]] = {
                "id": f"dn-{item['fingerprint'][:12]}-{params['atten_db']}",
                "path": str(dst),
                "kind": "audio",
                "fingerprint": file_fingerprint(dst),
                "duration": info["duration"],
                "probe": info,
                "origin": "ai_generated",
                "denoised_from": item["id"],
                "denoise": {"model": params["model_id"], "atten_db": params["atten_db"]},
            }
        ctx.check()
        with self.ws.lock:
            project = self.ws.project
            if project is None or project.document["id"] != params["project_id"]:
                return {"applied": False, "reason": "El proyecto ya no está abierto.", "timings": timings}
            clips = {c["id"]: c for t in project.document["timeline"]["tracks"] for c in t["clips"]}
            if all(
                (clips.get(cid, {}).get("params") or {}).get("audio_from")
                == (derived.get(clips.get(cid, {}).get("media_id")) or {}).get("id")
                for cid in params["clip_ids"]
            ):
                return {"applied": False, "reason": "Esos clips ya usan ese audio limpio.", "timings": timings}
            res = self.ws.edit({"op": "audio.denoise_model", "clip_ids": params["clip_ids"], "derived": derived})
        ctx.progress(1.0, None)
        return {"applied": True, "clips": len(params["clip_ids"]), "version": res["version"], "timings": timings}

    def clear_denoise_model(self, clip_ids: list[str]) -> dict:
        """Vuelve al audio original de esos clips (el audio limpio se conserva por si se vuelve a elegir)."""
        with self.ws.lock:
            doc = self.ws.require().document
            for cid in clip_ids:
                self._find(doc, cid)
        return self.ws.edit({"op": "clip.update", "clip_ids": clip_ids, "params": {"audio_from": None}})

    def ab_preview(self, clip_id: str, start_s: float = 0.0, duration_s: float = AB_SECONDS) -> dict:
        """Renderiza un tramo del clip SIN procesar (A) y CON su procesamiento (B) para compararlos de oído."""
        with self.ws.lock:
            doc = self.ws.require().document
            _t, clip, media = self._find(doc, clip_id)
            win_start, win_dur = self._window(clip)
            params = dict(clip.get("params") or {})
            clean = next((m for m in doc["media"] if m["id"] == params.get("audio_from")), None)
        chain = clip_chain(params)
        if not chain and clean is None:
            raise VeditError("audio.no_processing", "Ese clip no tiene procesamiento de audio que comparar.")
        if clean is not None and not Path(clean["path"]).is_file():
            raise VeditError("media.offline", "No se encuentra el audio limpio.", clean["path"])
        duration = max(0.2, min(duration_s, win_dur - start_s, 30.0))
        start = win_start + max(0.0, min(start_s, win_dur))
        key = hashlib.sha256(
            json.dumps(
                [media["fingerprint"], round(start, 3), round(duration, 3), chain, clean and clean["fingerprint"]],
                sort_keys=True,
            ).encode()
        ).hexdigest()[:24]
        folder = self.cache_dir / "ab" / key
        files = {"a": folder / "a.wav", "b": folder / "b.wav"}
        if not all(f.is_file() for f in files.values()):
            folder.mkdir(parents=True, exist_ok=True)
            for which, af in (("a", "anull"), ("b", ",".join(chain) or "anull")):
                source = clean["path"] if which == "b" and clean is not None else media["path"]
                cmd = [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-ss", f"{start:.6f}", "-t", f"{duration:.6f}",
                       "-i", source, "-vn", "-af", f"aformat=sample_rates=48000:channel_layouts=stereo,{af}",
                       "-c:a", "pcm_s16le", str(files[which])]  # fmt: skip
                proc = subprocess.run(
                    cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW
                )
                if proc.returncode != 0:
                    raise VeditError("audio.render_failed", "No se pudo preparar la comparación.", proc.stderr[-300:])
        a, b = analysis.decode_pcm(files["a"]), analysis.decode_pcm(files["b"])
        stats = {
            "noise_floor_before_db": round(analysis.noise_floor_db(a), 1),
            "noise_floor_after_db": round(analysis.noise_floor_db(b), 1),
            "rms_before_db": round(analysis.db(float((a**2).mean() ** 0.5)), 1),
            "rms_after_db": round(analysis.db(float((b**2).mean() ** 0.5)), 1),
        }
        return {"key": key, "duration_s": round(duration, 2), "start_s": round(start - win_start, 2), "stats": stats}

    def ab_file(self, key: str, which: str) -> Path:
        if which not in ("a", "b") or not key.isalnum():
            raise VeditError("audio.unknown", "Esa comparación no existe.")
        path = self.cache_dir / "ab" / key / f"{which}.wav"
        if not path.is_file():
            raise VeditError("audio.unknown", "Esa comparación no existe.")
        return path

    # ---- Ducking ------------------------------------------------------------------------------------
    def _voice_spans_source(self, media: dict, start_s: float, dur_s: float) -> list[tuple[float, float]]:
        """Tramos con voz del medio entre `start_s` y `start_s + dur_s`, en segundos del medio (con caché)."""
        key = hashlib.sha256(f"{media['fingerprint']}|{start_s:.3f}|{dur_s:.3f}".encode()).hexdigest()[:24]
        cached = self.cache_dir / "vad" / f"{key}.json"
        if cached.is_file():
            return [tuple(x) for x in json.loads(cached.read_text(encoding="utf-8"))]
        spans = [
            (start_s + a, start_s + b) for a, b in speech_spans(Path(media["path"]), start_s=start_s, duration_s=dur_s)
        ]
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps(spans), encoding="utf-8")
        return spans

    @staticmethod
    def _to_timeline(clip: dict, a: float, b: float) -> tuple[int, int] | None:
        """Tramo [a, b] (s del medio) → tiempo de la línea de tiempo dentro de ese clip, o None si queda fuera."""
        speed = speed_of(clip)
        if speed == 0:
            return None
        src_in = clip.get("source_in", 0)
        lo = max(int(a * F), src_in)
        hi = min(int(b * F), src_in + source_span(clip))
        if hi <= lo:
            return None
        return (
            clip["timeline_start"] + int(Fraction(lo - src_in) / speed),
            clip["timeline_start"] + int(Fraction(hi - src_in) / speed),
        )

    # ---- Sincronizar audio externo --------------------------------------------------------------------------
    SYNC_EXCERPT_S = 120  # de la cámara bastan 2 minutos
    SYNC_OTHER_MAX_S = 30 * 60  # de la grabadora se busca en los primeros 30 minutos

    def sync_external(self, clip_id: str, media_id: str, mute_camera: bool = True) -> dict:
        """Coloca el audio `media_id` (grabadora, micrófono de solapa) alineado con el sonido del clip `clip_id`, en una
        pista de audio, cubriendo el tramo del clip y vinculado a él; si `mute_camera`, silencia el sonido de la cámara.
        Todo en una operación deshacible."""
        with self.ws.lock:
            doc = self.ws.require().document
            _t, clip, cam = self._find(doc, clip_id)
            if speed_of(clip) != 1:
                raise VeditError("audio.sync_speed", "Sincroniza el clip a velocidad normal (luego puedes cambiarla).")
            ext = next((m for m in doc["media"] if m["id"] == media_id), None)
            if ext is None or ext["kind"] != "audio":
                raise VeditError("audio.sync_media", "Elige un archivo de audio de la biblioteca (la grabación externa).")
            if ext["id"] == cam["id"]:
                raise VeditError("audio.sync_media", "Ese es el mismo archivo que el del clip.")
            if not Path(ext["path"]).is_file():
                raise VeditError("media.offline", "No se encuentra el archivo de audio.", ext["path"])
            start, dur = self._window(clip)
            grid = Grid.of(doc)
        a = analysis.decode_pcm(Path(cam["path"]), start_s=start, duration_s=min(dur, self.SYNC_EXCERPT_S), sr=sync.SR, channels=1)
        b = analysis.decode_pcm(Path(ext["path"]), duration_s=self.SYNC_OTHER_MAX_S, sr=sync.SR, channels=1)
        found = sync.find_offset(a[:, 0], b[:, 0])
        if not found["reliable"]:
            raise VeditError(
                "audio.no_match",
                "No se encontró dónde coinciden las dos grabaciones con seguridad (¿son del mismo momento? ¿hay sonido en "
                "las dos?).",
                f"puntuación {found['score']}, único {found['ratio']}",
            )
        off = round(found["offset_s"] * F)  # segundo de la grabación que suena al comienzo del clip
        t0 = clip["timeline_start"]
        tl_start = t0 if off >= 0 else grid.snap(t0 - off)
        if tl_start < t0 - off:
            tl_start = grid.snap(tl_start + grid.frame)
        src_in = off + (tl_start - t0)  # sin redondear al fotograma: la sincronía se conserva por debajo del fotograma
        end = min(t0 + clip["duration"], tl_start + int(ext.get("duration", 0)) - src_in)
        if end - tl_start < grid.frame:
            raise VeditError("audio.no_overlap", "La grabación externa no cubre ningún momento de ese clip.")
        ops: list[dict] = [{"op": "clip.add", "media_id": ext["id"], "start": tl_start, "source_in": src_in,
                            "duration": end - tl_start, "link_with": clip_id}]  # fmt: skip
        if mute_camera:
            ops.append({"op": "clip.update", "clip_ids": [clip_id], "params": {"mute_audio": True}})
        state = self.ws.edit_batch(ops, "Sincronizar audio externo")
        return {
            "version": state["version"],
            "offset_s": round(found["offset_s"], 4),
            "score": found["score"],
            "ratio": found["ratio"],
            "covered_s": round((end - tl_start) / F, 2),
        }

    # ---- Multicámara ----------------------------------------------------------------------------------------
    def create_multicam(self, clip_id: str, media_ids: list[str]) -> dict:
        """Convierte el clip en multicámara con las cámaras `media_ids`, sincronizadas por su sonido con la del clip (sin
        modelo). El sonido del clip pasa a una pista de audio (vinculado): al cambiar de cámara no salta. Un paso."""
        with self.ws.lock:
            doc = self.ws.require().document
            _t, clip, ref = self._find(doc, clip_id)
            media = {m["id"]: m for m in doc["media"]}
            cams = []
            for mid in dict.fromkeys(media_ids):
                m = media.get(mid)
                if m is None or m["kind"] != "video" or mid == ref["id"]:
                    raise VeditError("multicam.bad_media", "Elige otros vídeos de la biblioteca como cámaras.")
                if not (m.get("probe") or {}).get("audio"):
                    raise VeditError("multicam.no_audio", f"«{Path(m['path']).name}» no tiene sonido: no se puede sincronizar.")
                if not Path(m["path"]).is_file():
                    raise VeditError("media.offline", "No se encuentra el archivo original.", m["path"])
                cams.append(m)
            if not cams:
                raise VeditError("multicam.bad_media", "Elige al menos otra cámara.")
            detach = not (clip.get("params") or {}).get("mute_audio") and not clip.get("link")
            ref_shift = clip["timeline_start"] - clip.get("source_in", 0)

        def audio(path: str, seconds: float):
            return analysis.decode_pcm(Path(path), duration_s=seconds, sr=sync.SR, channels=1)[:, 0]

        ref_all = audio(ref["path"], self.SYNC_OTHER_MAX_S)
        ref_head = ref_all[: self.SYNC_EXCERPT_S * sync.SR]
        angles, found = [], []
        for m in cams:
            # ¿Dónde suena el principio de esta cámara dentro de la principal? Si esta empezó antes, al revés.
            r = sync.find_offset(audio(m["path"], self.SYNC_EXCERPT_S), ref_all)
            shift = ref_shift + round(r["offset_s"] * F)
            if not r["reliable"]:
                r = sync.find_offset(ref_head, audio(m["path"], self.SYNC_OTHER_MAX_S))
                shift = ref_shift - round(r["offset_s"] * F)
            if not r["reliable"]:
                raise VeditError(
                    "audio.no_match",
                    f"No se encontró con seguridad dónde coincide el sonido de «{Path(m['path']).name}» con el del clip.",
                    f"puntuación {r['score']}, único {r['ratio']}",
                )
            angles.append({"media_id": m["id"], "shift": shift})
            found.append({"media_id": m["id"], "offset_s": round((shift - ref_shift) / F, 4), "score": r["score"]})
        ops: list[dict] = [{"op": "clip.multicam", "clip_id": clip_id, "angles": angles}]
        if detach:
            ops.append({"op": "clip.detach_audio", "clip_ids": [clip_id]})
        state = self.ws.edit_batch(ops, f"Crear multicámara ({len(angles) + 1} cámaras)")
        return {"version": state["version"], "angles": found, "audio_detached": detach}

    # ---- Ritmo ------------------------------------------------------------------------------------------------
    BEAT_NAME, BEAT_COLOR = "Ritmo", "purple"
    BEAT_MAX_S = 20 * 60  # se analizan como mucho 20 minutos del clip

    def mark_beats(self, clip_id: str, every: int = 1) -> dict:
        """Detecta el ritmo del audio del clip y pone un marcador «Ritmo» en cada tiempo (o cada `every` tiempos) dentro
        del clip, en una operación deshacible. Quita antes los marcadores de ritmo que hubiera dentro de ese clip."""
        if every not in (1, 2, 4, 8):
            raise VeditError("audio.bad_every", "Se puede marcar cada 1, 2, 4 u 8 tiempos.")
        with self.ws.lock:
            doc = self.ws.require().document
            _t, clip, media = self._find(doc, clip_id)
            if speed_of(clip) == 0:
                raise VeditError("audio.no_audio", "Un fotograma congelado no suena.")
            start, dur = self._window(clip)
            old = [m["id"] for m in doc["timeline"].get("markers") or [] if self._is_beat(m) and self._inside(clip, m["time"])]
        if dur < 4:
            raise VeditError("audio.too_short", "Hacen falta al menos 4 segundos de música para encontrar el ritmo.")
        x = analysis.decode_pcm(Path(media["path"]), start_s=start, duration_s=min(dur, self.BEAT_MAX_S), sr=beats.SR, channels=1)
        found = beats.detect(x[:, 0])
        if not found["beats"]:
            raise VeditError("audio.no_beats", "No se encontró un ritmo claro en ese audio.")
        ops = [{"op": "marker.delete", "marker_id": mid} for mid in old]
        placed = 0
        for t in found["beats"][::every]:
            span = self._to_timeline(clip, start + t, start + t + 1e-3)
            if span is None:
                continue
            ops.append({"op": "marker.add", "time": span[0], "name": self.BEAT_NAME, "color": self.BEAT_COLOR,
                        "comment": f"{found['bpm']:g} BPM".replace(".", ",")})  # fmt: skip
            placed += 1
        state = self.ws.edit_batch(ops, f"Marcar el ritmo ({placed} marcadores, {found['bpm']:g} BPM)".replace(".", ","))
        return {"version": state["version"], "bpm": found["bpm"], "markers": placed, "replaced": len(old)}

    def clear_beats(self) -> dict:
        """Quita todos los marcadores de ritmo (los demás marcadores no se tocan)."""
        with self.ws.lock:
            ids = [m["id"] for m in self.ws.require().document["timeline"].get("markers") or [] if self._is_beat(m)]
        if not ids:
            raise VeditError("audio.no_beats", "No hay marcadores de ritmo.")
        state = self.ws.edit_batch([{"op": "marker.delete", "marker_id": i} for i in ids], "Quitar marcadores de ritmo")
        return {"version": state["version"], "removed": len(ids)}

    @classmethod
    def _is_beat(cls, marker: dict) -> bool:
        return marker.get("name") == cls.BEAT_NAME and marker.get("color") == cls.BEAT_COLOR

    @staticmethod
    def _inside(clip: dict, t: int) -> bool:
        return clip["timeline_start"] <= t < clip["timeline_start"] + clip["duration"]

    def duck(
        self,
        music_clip_ids: list[str] | None = None,
        voice_clip_ids: list[str] | None = None,
        options: dict | None = None,
    ) -> dict:
        """Baja la música bajo la voz: detecta la voz (VAD local), calcula los keyframes de volumen de cada clip de
        música y los guarda como una sola operación deshacible (se pueden editar después)."""
        with self.ws.lock:
            doc = self.ws.require().document
            media = {m["id"]: m for m in doc["media"]}
            clips = [(t, c) for t in doc["timeline"]["tracks"] for c in t["clips"]]
            music = [c["id"] for t, c in clips if t["kind"] == "music"] if not music_clip_ids else list(music_clip_ids)
            if voice_clip_ids:
                voice = [(t, c) for t, c in clips if c["id"] in set(voice_clip_ids) and c.get("media_id") in media]
            else:
                voice = [
                    (t, c)
                    for t, c in clips
                    if t["kind"] in VOICE_TRACKS
                    and not t.get("muted")
                    and not (c.get("params") or {}).get("mute_audio")
                    and (m := media.get(c.get("media_id")))
                    and m["kind"] != "image"
                    and (m.get("probe") or {}).get("audio")
                ]
        if not music:
            raise VeditError("audio.no_music", "No hay clips de música. Añade música en una pista de música.")
        if not voice:
            raise VeditError("audio.no_voice", "No hay clips con voz (pistas de voz o de video con audio).")
        spans: list[dict] = []
        for _track, clip in voice:
            m = media[clip["media_id"]]
            start, dur = self._window(clip)
            for a, b in self._voice_spans_source(m, start, dur):
                mapped = self._to_timeline(clip, a, b)
                if mapped:
                    spans.append({"start": mapped[0], "end": mapped[1]})
        if not spans:
            raise VeditError("audio.no_speech", "No se detectó voz en el montaje: no se baja la música.")
        clean = {k: v for k, v in (options or {}).items() if k in ducking.DEFAULTS and v is not None}
        if "duck_db" in clean:
            self.ws.memory.note_choice("audio.duck_db", clean["duck_db"], ducking.DEFAULTS["duck_db"])
        else:
            habitual = self.ws.memory.value("audio.duck_db")  # tu bajada habitual, si la hay
            if habitual is not None:
                clean["duck_db"] = habitual
        res = self.ws.edit({"op": "audio.duck", "music_clip_ids": music, "spans": spans, **clean})
        speech_s = sum(s["end"] - s["start"] for s in spans) / F
        return {
            "ducked": res["info"]["ducked"],
            "speech_spans": len(spans),
            "speech_s": round(speech_s, 1),
            "options": {**ducking.DEFAULTS, **clean},
            "version": res["version"],
        }


__all__ = ["AudioService"]
