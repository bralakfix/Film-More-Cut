"""Servicio de voz y subtítulos: modelos locales, transcripción, edición de estilos y exportación de subtítulos.

Vive junto al espacio de trabajo (comparte su bloqueo, el proyecto abierto y la cola) pero concentra todo lo que
tiene que ver con IA local, para que el resto del backend no dependa de ella.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from vedit_ai.asr import engine as asr_engine
from vedit_ai.asr import profiles as asr_profiles
from vedit_ai.asr.cuda import MISSING_REASON, cuda_libs_ready
from vedit_ai.models import ModelManager
from vedit_ai.models.manager import LLAMA_SERVER_EXE
from vedit_core.errors import VeditError
from vedit_engine import system
from vedit_engine.captions import (
    SegmentRules,
    build_set,
    fit_style,
    group_words,
    list_fonts,
    load_presets,
    normalize_style,
    project_cues,
    to_ass,
    to_srt,
    to_vtt,
    validate_cues,
)
from vedit_engine.captions.model import F as FLICKS
from vedit_engine.captions.segment import MIN_WORD_FLICKS, words_from_transcript
from vedit_engine.captions.textedit import cut_label, word_cut_ranges
from vedit_engine.media import ffmpeg
from vedit_engine.render.runner import unique_path

from .jobs.queue import JobContext, JobType

if TYPE_CHECKING:
    from .workspace import Workspace

VRAM_MARGIN_MB = 400
SETTING_ACTIVE_ASR = "asr.model"
SETTING_ACTIVE_LLM = "llm.model"


def _fit_between(words: list[dict], lo: int, hi: int | None) -> list[dict]:
    """Ajusta palabras (ya en orden) al hueco [lo, hi]: recorta lo que pisa a los vecinos y quita las que no caben."""
    out: list[dict] = []
    for w in words:
        start = max(w["start"], lo, out[-1]["end"] if out else lo)
        end = w["end"] if hi is None else min(w["end"], hi)
        if end - start < MIN_WORD_FLICKS:
            continue
        out.append({**w, "start": start, "end": end})
    return out


def sample_cues(text: str, start_s: float, end_s: float) -> list[dict]:
    """Un subtítulo de muestra con el texto dado y las palabras repartidas por igual entre `start_s` y `end_s` (como
    los que produce `project_cues`, que es lo que lee `to_ass`). Sin texto, ninguno."""
    tokens = text.split()
    if not tokens:
        return []
    start, end = round(start_s * FLICKS), round(end_s * FLICKS)
    step = (end - start) / len(tokens)
    words = [
        {"id": f"m{i}", "text": tok, "start": round(start + i * step), "end": round(start + (i + 1) * step)}
        for i, tok in enumerate(tokens)
    ]
    return [{"id": "muestra", "text": " ".join(tokens), "start": start, "end": end, "words": words}]


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


class SubtitleService:
    def __init__(self, ws: Workspace, config_dir: Path, models_dir: Path, assets_dir: Path):
        self.ws = ws
        self.config_dir = config_dir
        self.fonts_dir = assets_dir / "fonts"
        self.user_styles_dir = config_dir / "caption-styles" / "user"
        self.transcripts_dir = ws.data_dir / "cache" / "transcripts"
        self.models = ModelManager(config_dir / "models.json", models_dir)

    def job_types(self) -> dict[str, JobType]:
        return {
            "models.download": JobType(self._job_download, resumable=True),
            # Descargar NO se reintenta desde Tareas: se reanuda desde «Modelos de IA», donde se acepta la licencia.
            "models.verify": JobType(self._job_verify, retry=lambda job: self.start_verify(job["params"]["model_id"])),
            "asr.transcribe": JobType(self._job_transcribe, retry=self._retry_transcribe),
        }

    def _retry_transcribe(self, job: dict) -> dict:
        """Se vuelve a pedir con las mismas opciones por `start_transcription`/`start_reprocess`, que comprueban otra vez
        el proyecto, el medio, el modelo y el dispositivo (la VRAM libre puede haber cambiado). Además: el archivo debe
        ser el mismo (huella) y, al reprocesar, deben seguir existiendo TODOS los subtítulos elegidos."""
        p = job["params"]
        device = p.get("device", "auto") if p.get("device_reason") == "elegido por el usuario" else "auto"
        if p.get("replace_segments"):
            with self.ws.lock:
                doc = self.ws.require().document
                cset = next((s for s in doc.get("captions") or [] if s["id"] == p.get("set_id")), None)
                existing = {s["id"] for s in cset["segments"]} if cset else set()
            if not set(p["replace_segments"]) <= existing:
                raise VeditError(
                    "job.retry_stale",
                    "Los subtítulos que se iban a reprocesar cambiaron: vuelve a elegirlos en Subtítulos.",
                )
            self.ws.check_media_unchanged(self.ws.media(cset["media_id"]))
            return self.start_reprocess(
                p["set_id"], p["replace_segments"], model_id=p.get("model_id"), profile=p.get("profile"),
                language=p.get("language"), device=device,
            )  # fmt: skip
        self.ws.check_media_unchanged(self.ws.media(p["media_id"]))
        return self.start_transcription(
            p["media_id"], profile=p.get("profile"), language=p.get("language"), model_id=p.get("model_id"),
            auto_adjust=p.get("auto_adjust", True), device=device,
        )  # fmt: skip

    # ---- Ajustes sencillos ---------------------------------------------------------------------
    def _get_setting(self, key: str) -> str | None:
        row = self.ws._index.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def _set_setting(self, key: str, value: str | None) -> None:
        with self.ws._index:
            if value is None:
                self.ws._index.execute("DELETE FROM settings WHERE key=?", (key,))
            else:
                self.ws._index.execute(
                    "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value),
                )

    # ---- Modelos -------------------------------------------------------------------------------
    def gpu_info(self) -> dict | None:
        gpus = system.nvidia_gpus()
        if not gpus:
            return None
        g = gpus[0]
        return {
            "name": g["name"],
            "vram_total_mb": g["vram_total_mb"],
            "vram_free_mb": g["vram_total_mb"] - g["vram_used_mb"],
        }

    def _strong_gpu(self) -> bool:
        """Hay GPU NVIDIA y el equipo no es básico (ADR-0017): en un equipo básico se prefieren los modelos ligeros."""
        return bool(self.gpu_info()) and not self.ws.hardware.tuning()["light_ai"]

    def active_asr(self) -> str | None:
        """Modelo activo: el elegido si sigue instalado; si no, el mejor instalado para este equipo."""
        chosen = self._get_setting(SETTING_ACTIVE_ASR)
        installed = self.models.installed_ids("asr")
        if chosen in installed:
            return chosen
        prefer = (
            ["whisper-large-v3-turbo", "whisper-small"]
            if self._strong_gpu()
            else ["whisper-small", "whisper-large-v3-turbo"]
        )
        return next((m for m in prefer if m in installed), None)

    def llm_runtime_exe(self) -> Path | None:
        """`llama-server.exe` del runtime instalado, o None. Con GPU NVIDIA, el de CUDA; sin ella, el de CPU y Vulkan
        (ADR-0017), que no necesita las DLL de NVIDIA. Si solo hay uno, ese."""
        installed = [
            m for m in self.models.installed_ids("runtime") if (self.models.path(m) / LLAMA_SERVER_EXE).is_file()
        ]
        if not installed:
            return None
        cuda = [m for m in installed if "cuda" in m]
        other = [m for m in installed if m not in cuda]
        order = cuda + other if self.gpu_info() and self.ws.hardware.gpu_for_ai() else other + cuda
        return self.models.path(order[0]) / LLAMA_SERVER_EXE

    def active_llm(self) -> str | None:
        installed = self.models.installed_ids("llm")
        chosen = self._get_setting(SETTING_ACTIVE_LLM)
        if chosen in installed:
            return chosen
        # Sin elegir: con una GPU NVIDIA que no sea de un equipo básico, el más capaz; si no, el más ligero (en la CPU, el
        # 1.7B va a ~10 tokens/s y usa ~2,2 GB de RAM; ADR-0017).
        big_first = ["qwen3-8b-q4km", "qwen3-4b-q4km", "qwen3-1.7b-q4km"]
        prefer = big_first if self._strong_gpu() else big_first[::-1]
        return next((m for m in prefer if m in installed), installed[0] if installed else None)

    def llm_status(self) -> dict:
        model = self.active_llm()
        runtime = self.llm_runtime_exe() is not None
        return {"runtime": runtime, "model": model, "ready": runtime and model is not None}

    def models_listing(self) -> dict:
        active = self.active_asr()
        active_llm = self.active_llm()
        return {
            "models": [{**m, "active": m["id"] in (active, active_llm)} for m in self.models.list()],
            "active_asr": active,
            "active_llm": active_llm,
            "llm": self.llm_status(),
            "gpu": self.gpu_info(),
            # Si las DLL de NVIDIA para transcribir por GPU están (entorno o paquete descargado): la ventana lo ofrece.
            "cuda_libs": cuda_libs_ready(self.models.models_dir),
            "models_dir": str(self.models.models_dir),
            "network_note": "La descarga es la única conexión de red de esta función; la transcripción funciona sin conexión.",
        }

    def set_active(self, model_id: str) -> None:
        kind = self.models.model(model_id)["kind"]
        if kind not in ("asr", "llm"):
            raise VeditError("models.not_selectable", "Ese elemento no se puede elegir como modelo activo.")
        if model_id not in self.models.installed_ids(kind):
            raise VeditError("models.not_installed", "Ese modelo no está instalado.")
        self._set_setting(SETTING_ACTIVE_ASR if kind == "asr" else SETTING_ACTIVE_LLM, model_id)

    def start_download(self, model_id: str, accept_license: bool, accept_bytes: int) -> dict:
        m = self.models.model(model_id)
        if not accept_license or accept_bytes != m["download_bytes"]:
            raise VeditError(
                "models.not_authorized",
                f"Para descargar «{m['name']}» hay que aceptar su licencia ({m['license']}) y confirmar su tamaño "
                f"({m['download_bytes'] / 1e6:.0f} MB).",
            )
        return self.ws.queue.submit(
            "models.download",
            {"model_id": model_id, "accept_license": True, "accept_bytes": accept_bytes},
            resources={"disk_io": 1},
            cache_key=f"download:{model_id}",
            label=f"Descargar {m['name']}",
        )

    def start_verify(self, model_id: str) -> dict:
        m = self.models.model(model_id)
        return self.ws.queue.submit(
            "models.verify",
            {"model_id": model_id},
            resources={"disk_io": 1},
            cache_key=f"verify:{model_id}",
            label=f"Verificar {m['name']}",
        )

    def uninstall(self, model_id: str) -> None:
        self.models.uninstall(model_id)
        for key in (SETTING_ACTIVE_ASR, SETTING_ACTIVE_LLM):
            if self._get_setting(key) == model_id:
                self._set_setting(key, None)

    def _job_download(self, ctx: JobContext, params: dict) -> dict:
        status = self.models.download(
            params["model_id"],
            accept_license=params["accept_license"],
            accept_bytes=params["accept_bytes"],
            progress=ctx.progress,
            check_cancel=ctx.check,
        )
        kind = self.models.model(params["model_id"])["kind"]
        if kind == "asr" and (self.active_asr() is None or self._get_setting(SETTING_ACTIVE_ASR) is None):
            self._set_setting(SETTING_ACTIVE_ASR, params["model_id"])
        elif kind == "llm" and self._get_setting(SETTING_ACTIVE_LLM) is None:
            self._set_setting(SETTING_ACTIVE_LLM, params["model_id"])
        return {"status": status}

    def _job_verify(self, ctx: JobContext, params: dict) -> dict:
        return self.models.verify(params["model_id"], progress=ctx.progress)

    # ---- Transcripción -------------------------------------------------------------------------
    def choose_device(self, model: dict, requested: str = "auto") -> tuple[str, str]:
        if requested == "cuda" and not cuda_libs_ready(self.models.models_dir):
            raise VeditError("asr.no_cuda_libs", MISSING_REASON)
        if requested in ("cuda", "cpu"):
            return requested, "elegido por el usuario"
        gpu = self.gpu_info()
        if gpu and not cuda_libs_ready(self.models.models_dir):
            return "cpu", "faltan las bibliotecas de NVIDIA para la GPU (se descargan en «Modelos de IA»)"
        if gpu and "gpu" in model["devices"] and gpu["vram_free_mb"] >= model.get("est_vram_mb", 0) + VRAM_MARGIN_MB:
            if not self.ws.hardware.gpu_for_ai():  # etapa 13: el usuario reservó la GPU (Sistema → Recursos)
                return "cpu", "la GPU está reservada en tus ajustes de recursos"
            return "cuda", f"GPU con {gpu['vram_free_mb']} MB libres"
        if gpu:
            return "cpu", "la GPU no tiene VRAM libre suficiente para este modelo"
        return "cpu", "no se detectó una GPU NVIDIA"

    def start_transcription(
        self,
        media_id: str,
        *,
        profile: str | None,
        language: str | None,
        model_id: str | None,
        auto_adjust: bool,
        device: str = "auto",
    ) -> dict:
        ws = self.ws
        with ws.lock:
            project = ws.require()
            media = ws.media(media_id)
            if media["kind"] == "image" or not media["probe"].get("audio"):
                raise VeditError("asr.no_audio", "Ese medio no tiene audio que transcribir.")
            if not Path(media["path"]).is_file():
                raise VeditError("media.offline", "No se encuentra el archivo original.", media["path"])
            project_id = project.document["id"]
        model_id = model_id or self.active_asr()
        if model_id is None:
            raise VeditError(
                "models.none_installed",
                "No hay ningún modelo de voz instalado. Descarga uno desde el panel de modelos.",
            )
        self.models.path(model_id)  # lanza «no instalado» con un mensaje claro
        model = self.models.model(model_id)
        dev, why = self.choose_device(model, device)
        name = Path(media["path"]).name
        return ws.queue.submit(
            "asr.transcribe",
            {
                "project_id": project_id,
                "media_id": media_id,
                "path": media["path"],
                "fingerprint": media["fingerprint"],
                "model_id": model_id,
                "profile": profile or asr_profiles.DEFAULT_PROFILE,
                "language": language,
                "auto_adjust": auto_adjust,
                "device": dev,
                "device_reason": why,
                "name": name,
            },
            project_id=project_id,
            resources={"gpu": 1} if dev == "cuda" else {"cpu_heavy": 2},
            label=f"Transcribir {name}",
        )

    def _cache_key(self, params: dict, revision: str, time_range) -> str:
        blob = json.dumps(
            {
                "f": params["fingerprint"],
                "m": params["model_id"],
                "r": revision,
                "l": params.get("language"),
                "p": params.get("profile"),
                "t": time_range,
            },
            sort_keys=True,
        )
        return hashlib.sha256(blob.encode()).hexdigest()[:32]

    def _run_asr(self, ctx: JobContext, params: dict, time_range) -> tuple[dict, bool]:
        """Resultado de la transcripción (de la caché si ya se hizo con los mismos datos) y si vino de caché."""
        model = self.models.model(params["model_id"])
        key = self._cache_key(params, model["source"]["revision"], time_range)
        cached = self.transcripts_dir / f"{key}.json"
        if cached.is_file():
            ctx.progress(0.95, "Transcripción reutilizada de la caché")
            return json.loads(cached.read_text(encoding="utf-8")), True
        result = asr_engine.transcribe(
            model_dir=self.models.path(params["model_id"]),
            ffmpeg=ffmpeg.find_ffmpeg().ffmpeg,
            media_path=Path(params["path"]),
            temp_dir=self.ws.temp_dir,
            profile=params.get("profile"),
            language=params.get("language"),
            device=params.get("device", "auto"),
            time_range=time_range,
            progress=lambda f, m=None: ctx.progress(f, m),
            on_process=ctx.on_process,
            threads=self.ws.hardware.ai_threads(),  # etapa 13: 0 = lo que decida faster-whisper
        )
        self.transcripts_dir.mkdir(parents=True, exist_ok=True)
        tmp = cached.with_suffix(".tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cached)
        return result, False

    def _rules(self, doc: dict) -> SegmentRules:
        # Al transcribir, cada subtítulo se corta a lo que cabe en el lienzo del proyecto (en vertical, líneas más cortas).
        settings = doc["settings"]
        style = fit_style(normalize_style(doc.get("caption_style")), settings["width"], settings["height"])
        return SegmentRules(max_chars=style["max_chars"], max_lines=style["max_lines"])

    def _job_transcribe(self, ctx: JobContext, params: dict) -> dict:
        ws = self.ws
        time_range = params.get("range")
        result, cached = self._run_asr(ctx, params, time_range)
        with ws.lock:
            project = ws.project
            if project is None or project.document["id"] != params["project_id"]:
                return {
                    "applied": False,
                    "reason": "El proyecto ya no está abierto.",
                    "cached": cached,
                    "language": result.get("language"),
                }
            doc = project.document
            if not any(seg.get("words") for seg in result.get("segments", [])):
                return {
                    "applied": False,
                    "reason": "No se detectó voz en el audio: no se creó ningún subtítulo.",
                    "cached": cached,
                    "language": result.get("language"),
                    "stats": result.get("stats"),
                }
            if params.get("replace_segments"):
                new_set = self._merge_reprocessed(doc, params, result)
                label = "Reprocesar subtítulos"
            else:
                new_set = build_set(
                    result,
                    params["media_id"],
                    _new_id,
                    self._rules(doc),
                    auto_adjust=params.get("auto_adjust", True),
                    source_extra={
                        "model_id": params["model_id"],
                        "profile": params.get("profile"),
                        "device_reason": params.get("device_reason"),
                        "cached": cached,
                    },
                )
                label = f"Transcribir {params['name']}"
            res = ws.edit({"op": "captions.set", "set": new_set, "label": label})
            if not params.get("replace_segments"):
                self._apply_habitual_style()
            words = sum(len(s["words"]) for s in new_set["segments"])
            uncertain = sum(1 for s in new_set["segments"] for w in s["words"] if w.get("uncertain"))
            return {
                "applied": True,
                "set_id": res["info"]["set_id"],
                "segments": len(new_set["segments"]),
                "words": words,
                "uncertain": uncertain,
                "language": result.get("language"),
                "cached": cached,
                "engine": result.get("engine"),
                "stats": result.get("stats"),
            }

    def _apply_habitual_style(self) -> None:
        """Primera transcripción del proyecto: el estilo de subtítulos habitual (memoria o perfil) pasa a ser el del proyecto.
        Si el proyecto ya tiene un estilo propio, no se toca."""
        doc = self.ws.require().document
        if doc.get("caption_style"):
            return
        preset_id = self.ws.memory.value("captions.preset")
        position = self.ws.memory.value("captions.position")
        if not preset_id and not position:
            return
        style: dict = {}
        if preset_id:
            found = next((p for p in self.styles()["presets"] if p["id"] == preset_id), None)
            if found:
                style = dict(found["style"])
        if position:
            style["position"] = position
        if style:
            try:
                self.ws.edit({"op": "caption.style", "style": style, "replace": bool(preset_id)})
            except VeditError:
                pass  # un estilo que no cambia nada no es un error

    # ---- Reprocesar un tramo -------------------------------------------------------------------
    def start_reprocess(
        self,
        set_id: str,
        segment_ids: list[str],
        *,
        model_id: str | None,
        profile: str | None,
        language: str | None,
        device: str = "auto",
    ) -> dict:
        ws = self.ws
        with ws.lock:
            project = ws.require()
            doc = project.document
            cset = next((s for s in doc.get("captions", []) if s["id"] == set_id), None)
            if cset is None:
                raise VeditError("captions.unknown_set", "Esos subtítulos no existen.")
            chosen = [s for s in cset["segments"] if s["id"] in set(segment_ids)]
            if not chosen:
                raise VeditError("captions.unknown_segment", "Elige al menos un subtítulo para reprocesar.")
            first, last = chosen[0]["words"][0]["start"], chosen[-1]["words"][-1]["end"]
            media = ws.media(cset["media_id"])
            project_id = doc["id"]
        model_id = model_id or self.active_asr()
        if model_id is None:
            raise VeditError("models.none_installed", "No hay ningún modelo de voz instalado.")
        self.models.path(model_id)
        dev, why = self.choose_device(self.models.model(model_id), device)
        # Unos segundos de contexto a cada lado: con solo el subtítulo (~2 s) Whisper a menudo no reconoce nada
        # («no encontró palabras»). Luego solo se conservan las palabras del tramo (keep_window).
        pad = 3.0
        lo, hi = max(0.0, first / 705_600_000 - pad), last / 705_600_000 + pad
        return ws.queue.submit(
            "asr.transcribe",
            {
                "project_id": project_id,
                "media_id": cset["media_id"],
                "path": media["path"],
                "fingerprint": media["fingerprint"],
                "model_id": model_id,
                "profile": profile or cset.get("source", {}).get("profile") or asr_profiles.DEFAULT_PROFILE,
                "language": language or cset.get("language"),
                "auto_adjust": True,
                "device": dev,
                "device_reason": why,
                "name": Path(media["path"]).name,
                "range": [lo, hi],
                "replace_segments": [s["id"] for s in chosen],
                "set_id": set_id,
                "keep_window": [first, last],
            },
            project_id=project_id,
            resources={"gpu": 1} if dev == "cuda" else {"cpu_heavy": 2},
            label=f"Reprocesar subtítulos de {Path(media['path']).name}",
        )

    def _merge_reprocessed(self, doc: dict, params: dict, result: dict) -> dict:
        """Sustituye los segmentos elegidos por los de la nueva transcripción de ese tramo."""
        cset = next(s for s in doc["captions"] if s["id"] == params["set_id"])
        ids = set(params["replace_segments"])
        first, last = params["keep_window"]
        idx = [i for i, s in enumerate(cset["segments"]) if s["id"] in ids]
        if not idx:
            # Otro reproceso del mismo tramo terminó antes y cambió sus subtítulos: se usan los que ocupan ese tramo.
            idx = [
                i for i, s in enumerate(cset["segments"])
                if s["words"] and s["words"][0]["start"] < last and s["words"][-1]["end"] > first
            ]  # fmt: skip
        if not idx:
            raise VeditError("captions.unknown_segment", "Los subtítulos a reprocesar ya no existen.")
        margin = 705_600_000 // 20
        words, _dropped = words_from_transcript(result, _new_id)
        words = [w for w in words if first - margin <= (w["start"] + w["end"]) // 2 <= last + margin]
        # Las palabras nuevas caben en el hueco libre entre el subtítulo anterior y el siguiente: con el contexto de
        # alrededor, Whisper puede situar una unos milisegundos dentro de un vecino y el proyecto exige orden temporal.
        segs = cset["segments"]
        lo = segs[idx[0] - 1]["words"][-1]["end"] if idx[0] > 0 and segs[idx[0] - 1]["words"] else 0
        hi = segs[idx[-1] + 1]["words"][0]["start"] if idx[-1] + 1 < len(segs) and segs[idx[-1] + 1]["words"] else None
        words = _fit_between(words, lo, hi)
        old_words = [w for i in idx for w in cset["segments"][i]["words"] if w.get("speaker")]
        for w in words:  # se conserva quién habla: el de la palabra anterior que más se solapa (o la más cercana)
            best = max(
                old_words,
                key=lambda o: (min(o["end"], w["end"]) - max(o["start"], w["start"]),
                               -abs((o["start"] + o["end"]) - (w["start"] + w["end"]))),
                default=None,
            )  # fmt: skip
            if best is not None:
                w["speaker"] = best["speaker"]
        if not words:
            raise VeditError(
                "asr.empty", "La nueva transcripción de ese tramo no encontró palabras; se conserva el texto actual."
            )
        new_segments = [{"id": _new_id(), "words": g} for g in group_words(words, self._rules(doc))]
        merged = json.loads(json.dumps(cset))
        merged["segments"][idx[0] : idx[-1] + 1] = new_segments
        merged["source"] = {
            **merged.get("source", {}),
            "reprocessed": {"model_id": params["model_id"], "segments": len(ids)},
        }
        return merged

    # ---- Consulta de subtítulos ----------------------------------------------------------------
    def _canvas(self, doc: dict) -> tuple[int, int, int]:
        from vedit_engine.timeline.model import Grid

        s = doc["settings"]
        return s["width"], s["height"], Grid.of(doc).frame

    def overview(self) -> dict:
        ws = self.ws
        with ws.lock:
            doc = ws.require().document
            cues = project_cues(doc)
            style = normalize_style(doc.get("caption_style"))
            w, h, frame = self._canvas(doc)
            sets = []
            for s in doc.get("captions", []):
                words = [w_ for seg in s["segments"] for w_ in seg["words"]]
                sets.append(
                    {
                        "id": s["id"],
                        "media_id": s["media_id"],
                        "language": s.get("language"),
                        "segments": len(s["segments"]),
                        "words": len(words),
                        "uncertain": sum(1 for w_ in words if w_.get("uncertain")),
                        "source": {k: v for k, v in (s.get("source") or {}).items() if k != "dropped_segments"},
                        "dropped": len((s.get("source") or {}).get("dropped_segments") or []),
                        "speakers": s.get("speakers") or [],
                    }
                )
            return {
                "sets": sets,
                "style": style,
                "cues": cues,
                "report": validate_cues(cues, style, w, h, frame),
                "has_model": self.active_asr() is not None,
            }

    def ass_text(self, width: int | None = None, height: int | None = None) -> str:
        with self.ws.lock:
            doc = self.ws.require().document
            cues = project_cues(doc)
            return to_ass(
                cues, doc.get("caption_style"), width or doc["settings"]["width"], height or doc["settings"]["height"]
            )

    # Muestra de la vista previa del estilo (etapa 8 original del plan A–H, F): un subtítulo de prueba con tiempos
    # sintéticos, en un bucle corto para ver el resaltado y las animaciones.
    SAMPLE_LOOP_S = 3.2
    SAMPLE_START_S = 0.3
    SAMPLE_END_S = 2.9
    SAMPLE_MAX_CHARS = 300

    def ass_preview(self, style: dict, text: str) -> dict:
        """ASS de una muestra con un estilo en borrador, sin tocar el proyecto (ni su versión, ni el historial, ni las
        preferencias). Es `to_ass` con el lienzo del proyecto, así que la muestra se ve como se exportaría."""
        text = (text or "").strip()
        if len(text) > self.SAMPLE_MAX_CHARS:
            raise VeditError(
                "captions.preview_text", f"El texto de muestra admite hasta {self.SAMPLE_MAX_CHARS} caracteres."
            )
        with self.ws.lock:
            w, h, _ = self._canvas(self.ws.require().document)
        normalized = normalize_style(style, fonts=self._families())  # lanza el error del campo si algo no vale
        return {
            "ass": to_ass(sample_cues(text, self.SAMPLE_START_S, self.SAMPLE_END_S), normalized, w, h),
            "width": w,
            "height": h,
            "loop_seconds": self.SAMPLE_LOOP_S,
        }

    def cut_words(self, picks: list[tuple[str, str]], ripple: bool = True) -> dict:
        """Edición por transcripción: quita del montaje el tramo de las palabras elegidas (todas las pistas a la vez,
        cerrando el hueco) como un solo paso deshacible. Los tiempos se calculan con el montaje de ahora mismo."""
        with self.ws.lock:
            doc = self.ws.require().document
            cues = project_cues(doc)
            ranges = word_cut_ranges(cues, picks)
            return self.ws.edit({
                "op": "timeline.remove_ranges",
                "ranges": [{"start": s, "end": e} for s, e in ranges],
                "ripple": ripple,
                "label": cut_label(cues, picks),
            })  # fmt: skip

    def export_file(self, fmt: str, name: str | None) -> dict:
        with self.ws.lock:
            doc = self.ws.require().document
            return self.write_cues(doc, fmt, (name or doc["name"]).strip() or "subtitulos")

    def write_cues(self, doc: dict, fmt: str, base: str) -> dict:
        """Escribe en la carpeta de exportación los subtítulos que se ven en el montaje de `doc` (también sirve para un
        documento con los subtítulos traducidos que aún no se aplicaron)."""
        if fmt not in ("srt", "vtt", "ass"):
            raise VeditError("captions.bad_format", "El formato debe ser srt, vtt o ass.")
        cues = project_cues(doc)
        if not cues:
            raise VeditError("captions.empty", "No hay subtítulos visibles en el montaje que exportar.")
        style = doc.get("caption_style")
        w, h, _ = self._canvas(doc)
        text = {"srt": to_srt(cues, style), "vtt": to_vtt(cues, style), "ass": to_ass(cues, style, w, h)}[fmt]
        folder = self.ws.exports_dir
        folder.mkdir(parents=True, exist_ok=True)
        path = unique_path(folder, base).with_suffix(f".{fmt}")
        n = 2
        while path.exists():
            path = path.with_name(f"{path.stem.split(' (')[0]} ({n}).{fmt}")
            n += 1
        path.write_text(text, encoding="utf-8")
        return {"path": str(path), "format": fmt, "cues": len(cues), "bytes": path.stat().st_size}

    # ---- Estilos --------------------------------------------------------------------------------
    def fonts(self) -> list[dict]:
        return list_fonts(self.fonts_dir)

    def styles(self) -> dict:
        return {
            "presets": load_presets(self.config_dir / "caption-styles", self.user_styles_dir),
            "fonts": self.fonts(),
        }

    def _families(self) -> list[str]:
        return [f["family"] for f in self.fonts()]

    def apply_style(self, style: dict, replace: bool = False) -> dict:
        normalize_style(
            style, base=None if replace else self.ws.require().document.get("caption_style"), fonts=self._families()
        )
        result = self.ws.edit({"op": "caption.style", "style": style, "replace": replace})
        preset = next((p for p in self.styles()["presets"] if p["style"]["name"] == style.get("name")), None)
        if not replace and "position" in style:
            self.ws.memory.note_choice("captions.position", style["position"], "bottom")
        if replace and preset:  # elegiste un estilo guardado: si no es el habitual, cuenta como corrección
            self.ws.memory.note_choice("captions.preset", preset["id"])
        return result

    def save_style(self, style_id: str | None, name: str, style: dict, description: str = "") -> dict:
        name = (name or "").strip()
        if not name:
            raise VeditError("captions.bad_style", "El estilo necesita un nombre.")
        full = normalize_style({**style, "name": name}, fonts=self._families())
        slug = re.sub(r"[^a-z0-9]+", "-", (style_id or name).lower()).strip("-") or "estilo"
        builtin = {p["id"] for p in load_presets(self.config_dir / "caption-styles")}
        if slug in builtin:
            slug = f"{slug}-personal"
        full["preset"] = slug
        self.user_styles_dir.mkdir(parents=True, exist_ok=True)
        (self.user_styles_dir / f"{slug}.json").write_text(
            json.dumps({"id": slug, "description": description, **full}, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return {"id": slug, "style": full}

    def delete_style(self, style_id: str) -> None:
        path = self.user_styles_dir / f"{style_id}.json"
        if not re.fullmatch(r"[a-z0-9-]+", style_id) or not path.is_file():
            raise VeditError(
                "captions.unknown_style", "Ese estilo guardado no existe (los estilos incluidos no se pueden borrar)."
            )
        path.unlink()
