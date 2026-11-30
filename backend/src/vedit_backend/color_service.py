"""Servicio de color (Fase 5): presets, balance de blancos, perfil del material y la LUT 3D para la vista previa."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.color import analysis, bake, is_identity, load_cube, to_cube, validate
from vedit_engine.color.scopes import scopes, vector_target
from vedit_engine.render.runner import unique_path
from vedit_engine.render.snapshot import save_frame
from vedit_engine.timeline import timeline_to_source

if TYPE_CHECKING:
    from .workspace import Workspace

F = tb.FLICKS_PER_SECOND
LUT_SIZE = 33


class ColorService:
    def __init__(self, ws: Workspace, config_dir: Path):
        self.ws = ws
        self.builtin_dir = config_dir / "color-presets"
        self.user_dir = config_dir / "color-presets" / "user"

    # ---- Presets --------------------------------------------------------------------------------------
    def presets(self, media_id: str | None = None) -> dict:
        items = analysis.load_presets(self.builtin_dir, self.user_dir)
        suggested: list[str] = []
        if media_id:
            camera = (self.ws.media(media_id).get("probe") or {}).get("camera") or {}
            make, model = (camera.get("make") or "").lower(), (camera.get("model") or "").lower()
            for p in items:
                m = p.get("camera")
                if (
                    m
                    and (not m.get("make") or m["make"].lower() in make)
                    and (not m.get("model_contains") or m["model_contains"].lower() in model)
                ):
                    suggested.append(p["id"])
        return {"presets": items, "suggested": suggested}

    def save_preset(self, name: str, color: dict, description: str = "", preset_id: str | None = None) -> dict:
        name = (name or "").strip()
        if not name:
            raise VeditError("color.bad_preset", "El preset necesita un nombre.")
        validate(color)
        plain = unicodedata.normalize("NFKD", preset_id or name).encode("ascii", "ignore").decode()
        slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-") or "preset"
        builtin = {p["id"] for p in analysis.load_presets(self.builtin_dir)}
        if slug in builtin:
            slug = f"{slug}-personal"
        self.user_dir.mkdir(parents=True, exist_ok=True)
        data = {"schema_version": 1, "id": slug, "name": name, "description": description, "color": color}
        (self.user_dir / f"{slug}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"id": slug, "preset": data}

    def delete_preset(self, preset_id: str) -> None:
        path = self.user_dir / f"{preset_id}.json"
        if not re.fullmatch(r"[a-z0-9-]+", preset_id) or not path.is_file():
            raise VeditError("color.unknown_preset", "Ese preset no existe (los incluidos no se pueden borrar).")
        path.unlink()

    # ---- Perfil del material ---------------------------------------------------------------------------
    def profile(self, media_id: str) -> dict:
        media = self.ws.media(media_id)
        if media["kind"] == "audio":
            raise VeditError("color.no_video", "Ese medio no tiene imagen.")
        return analysis.detect_profile(media.get("probe") or {})

    # ---- LUT para la vista previa --------------------------------------------------------------------------
    SCOPE_WIDTH = 480  # los monitores no necesitan más resolución

    def scopes(self, time: int) -> dict:
        """Histograma, forma de onda y vectorscopio del fotograma del montaje en `time`, tal como se exportaría (con el
        color, los efectos y los gráficos; sin subtítulos grabados)."""
        import copy
        import shutil
        import uuid

        with self.ws.lock:
            doc = copy.deepcopy(self.ws.require().document)
        work = self.ws._ensure(self.ws.temp_dir) / f"monitores-{uuid.uuid4().hex[:8]}"
        try:
            png = save_frame(doc, time, work, work / "t", "monitor", burn_captions=False, fonts_dir=self.ws.speech.fonts_dir,
                             scene_cache=self.ws._ensure(self.ws.data_dir / "cache" / "scenes"))  # fmt: skip
            frame = analysis.extract_frame(png, 0.0, width=self.SCOPE_WIDTH)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        result = scopes(frame)
        # Marcas del vectorscopio: los colores puros al 75 % (barras de color).
        result["targets"] = {name: vector_target(rgb) for name, rgb in (
            ("R", (0.75, 0, 0)), ("Mg", (0.75, 0, 0.75)), ("B", (0, 0, 0.75)), ("Cy", (0, 0.75, 0.75)),
            ("G", (0, 0.75, 0)), ("Yl", (0.75, 0.75, 0)))}  # fmt: skip
        result["time"] = time
        return result

    def lut_bytes(self, color: dict) -> bytes:
        """Tabla 3D del color como float32 RGB, con el rojo variando más rápido (orden de un .cube y de una textura 3D
        de WebGL: x = rojo, y = verde, z = azul)."""
        validate(color)
        user = load_cube(color["lut"]) if color.get("lut") else None
        lut = bake(color, LUT_SIZE, user)
        return np.transpose(lut, (2, 1, 0, 3)).astype("<f4").tobytes()

    def export_lut(self, clip_id: str, name: str | None = None) -> dict:
        """Guarda el color del clip como LUT 3D `.cube` en la carpeta de exportación: la misma tabla que usa la
        exportación, para llevar la corrección a otro programa o a otro proyecto."""
        with self.ws.lock:
            clip = next(
                (c for t in self.ws.require().document["timeline"]["tracks"] for c in t["clips"] if c["id"] == clip_id),
                None,
            )
        if clip is None:
            raise VeditError("timeline.unknown_clip", "Ese clip no existe.", clip_id)
        color = (clip.get("params") or {}).get("color") or {}
        if is_identity(color):
            raise VeditError("color.nothing_to_export", "Este clip no tiene corrección de color que guardar.")
        user = load_cube(color["lut"]) if color.get("lut") else None
        clean = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip())[:60] or "correccion"
        out = unique_path(self.ws._ensure(self.ws.exports_dir), clean, ".cube")
        out.write_text(to_cube(bake(color, LUT_SIZE, user), clean), encoding="utf-8")
        return {"path": str(out), "size": LUT_SIZE}

    AUTO_SAMPLES = 5  # fotogramas del clip que se analizan (repartidos por su duración)
    MATCH_REACH = 1.25  # igualar: si la corrección pide un 25 % más de lo que dan las ruedas, se avisa

    def auto_color(self, clip_ids: list[str], strength: float = analysis.AUTO_DEFAULT_STRENGTH) -> dict:
        """Color automático (estadístico, sin modelo) de cada clip, calculado con varios fotogramas suyos. Cambia solo
        temperatura, matiz, exposición y contraste (conserva LUT, curva y lo demás) en UNA operación deshacible."""
        if not clip_ids:
            raise VeditError("color.nothing_selected", "Elige al menos un clip con imagen.")
        if not 0 < strength <= 1:
            raise VeditError("color.bad_strength", "La intensidad debe estar entre 1 y 100 %.")
        with self.ws.lock:
            doc = self.ws.require().document
            media = {m["id"]: m for m in doc["media"]}
            clips = {c["id"]: c for t in doc["timeline"]["tracks"] for c in t["clips"]}
            targets = []
            for cid in clip_ids:
                clip = clips.get(cid)
                if clip is None:
                    raise VeditError("timeline.unknown_clip", "Ese clip no existe.", cid)
                m = media.get(clip.get("media_id"))
                if m is None or m["kind"] == "audio":
                    raise VeditError("color.no_video", "Ese clip no tiene imagen.")
                if not Path(m["path"]).is_file():
                    raise VeditError("media.offline", "No se encuentra el archivo original.", m["path"])
                targets.append((clip, m))
        edits, found = [], {}
        for clip, m in targets:
            result = analysis.auto_color(self._frames(clip, m), strength)
            found[clip["id"]] = result
            color = {**((clip.get("params") or {}).get("color") or {})}
            color.update({k: result[k] for k in ("temperature", "tint", "exposure", "contrast")})
            edits.append({"op": "clip.update", "clip_ids": [clip["id"]], "params": {"color": color}})
        label = "Color automático" + ("" if len(edits) == 1 else f" ({len(edits)} clips)")
        state = self.ws.edit_batch(edits, label)
        return {"version": state["version"], "clips": found, "strength": strength}

    def _frames(self, clip: dict, m: dict) -> list[np.ndarray]:
        """Varios fotogramas repartidos por el clip (uno si es una imagen)."""
        if m["kind"] == "image":
            return [analysis.extract_frame(Path(m["path"]), 0)]
        n = self.AUTO_SAMPLES
        times = [clip["timeline_start"] + clip["duration"] * (i + 0.5) / n for i in range(n)]
        return [analysis.extract_frame(Path(m["path"]), timeline_to_source(clip, int(t)) / F) for t in times]

    def _visual_clip(self, doc: dict, clip_id: str) -> tuple[dict, dict]:
        clips = {c["id"]: (c, t["kind"]) for t in doc["timeline"]["tracks"] for c in t["clips"]}
        media = {m["id"]: m for m in doc["media"]}
        if clip_id not in clips:
            raise VeditError("timeline.unknown_clip", "Ese clip no existe.", clip_id)
        clip, track_kind = clips[clip_id]
        m = media.get(clip.get("media_id"))
        if m is None or m["kind"] == "audio" or track_kind in ("audio", "music", "voice"):
            raise VeditError("color.no_video", "Ese clip no tiene imagen.")
        if not Path(m["path"]).is_file():
            raise VeditError("media.offline", "No se encuentra el archivo original.", m["path"])
        return clip, m

    def match(self, clip_ids: list[str], reference_id: str, strength: float = 1.0) -> dict:
        """Iguala el color de los clips con el de referencia (media y dispersión por canal, con las ruedas de sombras y
        luces), en UNA operación deshacible. El resto del color de cada clip se conserva."""
        if not clip_ids or reference_id in clip_ids:
            raise VeditError("color.bad_match", "Elige uno o más clips y otro clip distinto como referencia.")
        if not 0 < strength <= 1:
            raise VeditError("color.bad_strength", "La intensidad debe estar entre 1 y 100 %.")
        with self.ws.lock:
            doc = self.ws.require().document
            ref_clip, ref_media = self._visual_clip(doc, reference_id)
            targets = [self._visual_clip(doc, cid) for cid in clip_ids]
        ref_frames = self._frames(ref_clip, ref_media)
        ref_color = (ref_clip.get("params") or {}).get("color")
        edits, found, limited = [], {}, []
        for clip, m in targets:
            color = {**((clip.get("params") or {}).get("color") or {})}
            color["wheels"], reach = analysis.match_color(self._frames(clip, m), ref_frames, color, ref_color, strength)
            found[clip["id"]] = color["wheels"]
            if reach > self.MATCH_REACH:
                limited.append(clip["id"])  # las ruedas no llegan: las imágenes son demasiado distintas
            edits.append({"op": "clip.update", "clip_ids": [clip["id"]], "params": {"color": color}})
        state = self.ws.edit_batch(edits, "Igualar color" + ("" if len(edits) == 1 else f" ({len(edits)} clips)"))
        return {"version": state["version"], "clips": found, "limited": limited}

    # ---- Balance de blancos --------------------------------------------------------------------------------
    def white_balance(
        self, clip_id: str, time: int | None = None, point: dict | None = None, radius: float = 0.02
    ) -> dict:
        """Temperatura y matiz que vuelven neutro un punto del fotograma (cuentagotas) o, sin punto, la escena entera
        (balance automático con el método del «mundo gris», ignorando negros, quemados y colores muy saturados)."""
        with self.ws.lock:
            doc = self.ws.require().document
            clip, media = None, None
            for t in doc["timeline"]["tracks"]:
                for c in t["clips"]:
                    if c["id"] == clip_id:
                        clip = c
            if clip is None:
                raise VeditError("timeline.unknown_clip", "Ese clip no existe.", clip_id)
            media = next((m for m in doc["media"] if m["id"] == clip.get("media_id")), None)
            if media is None or media["kind"] == "audio":
                raise VeditError("color.no_video", "Ese clip no tiene imagen.")
            if not Path(media["path"]).is_file():
                raise VeditError("media.offline", "No se encuentra el archivo original.", media["path"])
            base = dict((clip.get("params") or {}).get("color") or {})
            at = (
                clip["timeline_start"]
                if time is None
                else min(max(time, clip["timeline_start"]), clip["timeline_start"] + clip["duration"] - 1)
            )
            src = timeline_to_source(clip, at)
        frame = (
            analysis.extract_frame(Path(media["path"]), src / F)
            if media["kind"] != "image"
            else analysis.extract_frame(Path(media["path"]), 0)
        )
        if point:
            if not isinstance(point, dict) or not all(
                isinstance(point.get(k), int | float) and 0 <= point[k] <= 1 for k in ("x", "y")
            ):
                raise VeditError("color.bad_point", "El punto debe indicarse como {x, y} entre 0 y 1.")
            patch = analysis.sample_point(frame, float(point["x"]), float(point["y"]), radius)
            method = "cuentagotas"
        else:
            patch = analysis.gray_world_patch(frame)
            method = "automático"
        result = analysis.wb_from_patch(patch, base)
        return {**result, "method": method, "patch": [round(float(v), 1) for v in patch]}
