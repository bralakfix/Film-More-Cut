"""Servicio de perfiles de edición (Fase 7): los incluidos, los del usuario y su aplicación a un proyecto como instantánea."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from vedit_core.errors import VeditError
from vedit_engine import profiles
from vedit_engine.captions import load_presets
from vedit_engine.timeline import apply_steps, edit_step

if TYPE_CHECKING:
    from .workspace import Workspace

PROFILE_GRAPHIC_KEYS = ("accent", "text_color", "panel", "font")


class ProfileService:
    def __init__(self, ws: Workspace, config_dir: Path):
        self.ws = ws
        self.config_dir = config_dir
        self.builtin_dir = config_dir / "editing-profiles"
        self.user_dir = self.builtin_dir / "user"

    # ---- Catálogo --------------------------------------------------------------------------------
    def _references(self) -> dict:
        return {
            "caption_presets": {p["id"] for p in load_presets(self.config_dir / "caption-styles", self.ws.speech.user_styles_dir)},
            "export_profiles": {p["id"] for p in self.ws.export_profiles(self.config_dir)},
            "transitions": {r.id for r in self.ws.graphics.records() if r.manifest and r.manifest.get("type") == "transition"},
        }  # fmt: skip

    def _all(self) -> list[dict]:
        return profiles.load_profiles(self.builtin_dir, self.user_dir)

    def listing(self) -> dict:
        refs = self._references()
        out = [{**p, "problems": profiles.check_references(p, **refs)} for p in self._all()]
        with self.ws.lock:
            snapshot = self.ws.project.document["settings"].get("editing_profile") if self.ws.project else None
        return {"profiles": out, "applied": snapshot, "references": {k: sorted(v) for k, v in refs.items()}}

    def get(self, profile_id: str) -> dict:
        return profiles.get_profile(self._all(), profile_id)

    def save(self, profile: dict) -> dict:
        ids = {p["id"] for p in self._all() if p.get("builtin")}
        return profiles.save_user_profile(profile, self.user_dir, ids)

    def delete(self, profile_id: str) -> None:
        if any(p["id"] == profile_id and p.get("builtin") for p in self._all()):
            raise VeditError(
                "profile.builtin", "Los perfiles incluidos no se pueden borrar. Crea una copia propia para cambiarlos."
            )
        profiles.delete_user_profile(profile_id, self.user_dir)

    # ---- En el proyecto --------------------------------------------------------------------------
    def applied(self) -> dict | None:
        with self.ws.lock:
            return self.ws.require().document["settings"].get("editing_profile")

    def apply(self, profile_id: str, *, canvas: bool = True, captions: bool = True) -> dict:
        """Guarda la instantánea del perfil en el proyecto (y su formato de pantalla y estilo de subtítulos si se pide).
        Todo ocurre en UNA operación deshacible."""
        profile = self.get(profile_id)
        refs = self._references()
        with self.ws.lock:
            project = self.ws.require()
            doc = project.document
            steps = [edit_step({"op": "profile.set", "profile": profiles.make_snapshot(profile)})]
            notes: list[str] = []
            settings = doc["settings"]
            size = profile.get("canvas") or {}
            if canvas and size and (size.get("width"), size.get("height")) != (settings["width"], settings["height"]):
                steps.append(edit_step({"op": "settings.update", "width": size["width"], "height": size["height"]}))
                notes.append(f"Formato de pantalla: {size['width']}×{size['height']}.")
            preset = (profile.get("captions") or {}).get("preset")
            if captions and preset:
                found = next(
                    (
                        p
                        for p in load_presets(self.config_dir / "caption-styles", self.ws.speech.user_styles_dir)
                        if p["id"] == preset
                    ),
                    None,
                )
                if found and doc.get("captions"):
                    steps.append(edit_step({"op": "caption.style", "style": found["style"], "replace": True}))
                    notes.append(f"Estilo de subtítulos: {preset}.")
                elif found:
                    notes.append(f"El estilo de subtítulos «{preset}» se usará al transcribir.")
            result, _ = apply_steps(doc, steps, f"Perfil de edición: {profile['name']}")
            project.apply("profile.set", result.label, result.patch)
            state = self.ws._changed()
        return {
            "version": state["version"],
            "applied": state["document"]["settings"]["editing_profile"],
            "notes": notes,
            "problems": profiles.check_references(profile, **refs),
        }

    def clear(self) -> dict:
        return self.ws.edit({"op": "profile.set", "profile": None})

    def update(self, section: str, values: dict) -> dict:
        """Cambia una sección del perfil del PROYECTO (no del perfil de origen): el proyecto queda con su copia «editada»."""
        return self.ws.edit({"op": "profile.update", "section": section, "values": values})

    def reset(self) -> dict:
        """Vuelve a copiar el perfil de origen sobre la copia del proyecto (descarta los ajustes propios del proyecto)."""
        snapshot = self.applied()
        if not snapshot:
            raise VeditError("profile.none", "El proyecto no tiene un perfil aplicado.")
        return self.apply(snapshot["source_id"], canvas=False, captions=False)

    def save_from_project(self, name: str) -> dict:
        """Guarda como perfil propio la copia (con sus ajustes) del proyecto."""
        snapshot = self.applied()
        if not snapshot:
            raise VeditError("profile.none", "El proyecto no tiene un perfil aplicado.")
        data = dict(snapshot["profile"])
        data.pop("id", None)
        data["name"] = name.strip() or data.get("name", "Perfil")
        data["based_on"] = snapshot["source_id"]
        return self.save(data)

    # ---- Ajustes que el resto del programa consulta -----------------------------------------------
    def graphic_params(self, template: str, params: dict) -> dict:
        """Colores y fuente del perfil para un gráfico nuevo (solo los que la plantilla admite y no se indicaron)."""
        snapshot = self.applied() if self.ws.project else None
        graphics = profiles.effective(snapshot, "graphics")
        if not graphics:
            return params
        try:
            props = (self.ws.graphics.record(template).manifest or {}).get("config_schema", {}).get("properties", {})
        except VeditError:
            return params
        extra = {k: graphics[k] for k in PROFILE_GRAPHIC_KEYS if k in graphics and k in props and k not in params}
        return {**params, **extra}
