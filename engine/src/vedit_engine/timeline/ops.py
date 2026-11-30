"""Operaciones de edición sobre el documento del proyecto (M04).

`apply_edit(doc, {"op": "clip.split", ...})` devuelve un parche JSON listo para `Project.apply`.
Las operaciones no escriben nada: calculan el nuevo estado, lo validan y devuelven el diff.
Así cada edición —manual, de la IA o de un comentario— pasa por las mismas reglas y es reversible.
"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fractions import Fraction

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

from .. import animations, automation, profiles, speed_ramp
from ..audio import ducking
from ..effects import apply as effects_apply
from ..graphics import scene as scene_mod
from ..graphics import template as scene_template
from ..plugins import PluginCatalog
from .model import (
    AUDIO_TRACK_KINDS,
    DEFAULT_IMAGE_SECONDS,
    EDITABLE_TRACK_KINDS,
    MAX_SPEED,
    MIN_SPEED,
    TRACK_ACCEPTS,
    TRACK_LABELS,
    TRACK_VOLUME_RANGE,
    Grid,
    clip_end,
    fail,
    sequence_refs,
    source_span,
    speed_of,
    tracks_end,
)
from .validate import validate_params, validate_semantics

IdFactory = Callable[[], str]


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class EditResult:
    label: str
    patch: list[dict]
    info: dict = field(default_factory=dict)


class _Ctx:
    def __init__(self, doc: dict, ids: IdFactory):
        self.doc = doc
        self.ids = ids
        self.settings = copy.deepcopy(doc["settings"])
        self.tracks = copy.deepcopy(doc["timeline"]["tracks"])
        self.media = {m["id"]: m for m in doc["media"]}
        # Los subtítulos se copian solo si la operación los usa: con 2 h 44 min son 1,7 MB y copiarlos en cada edición
        # (aunque fuera quitar una sección) costaba ~0,9 s.
        self._captions: list[dict] | None = None
        self.caption_style = copy.deepcopy(doc.get("caption_style"))
        self.versions = copy.deepcopy(doc.get("versions") or [])
        self.markers = copy.deepcopy(doc["timeline"].get("markers") or [])
        self.media_folders: list[str] = list(doc.get("media_folders") or [])
        self.sequences: list[dict] = copy.deepcopy(doc.get("sequences") or [])  # secuencias anidadas (clips compuestos)
        self.new_media: list[dict] = []  # medios derivados que añade la operación (audio limpio por modelo)
        self.updated_media: dict[str, dict] = {}  # copias de medios que la operación modifica (secciones)
        self.info: dict = {}
        self.scoped = False  # la operación se hace dentro de un clip compuesto (ver apply_edit)

    @property
    def grid(self) -> Grid:
        fps = self.settings["fps"]
        return Grid(Fraction(fps["num"], fps["den"]))

    def track(self, track_id: str) -> dict:
        for t in self.tracks:
            if t["id"] == track_id:
                return t
        raise fail("unknown_track", "Esa pista no existe.", track_id)

    def clip(self, clip_id: str) -> tuple[dict, dict]:
        for t in self.tracks:
            for c in t["clips"]:
                if c["id"] == clip_id:
                    return t, c
        raise fail("unknown_clip", "Ese clip no existe.", clip_id)

    def unlocked_clip(self, clip_id: str) -> tuple[dict, dict]:
        track, clip = self.clip(clip_id)
        self.assert_unlocked(track)
        return track, clip

    @staticmethod
    def assert_unlocked(track: dict) -> None:
        if track.get("locked"):
            raise fail("track_locked", f"La pista «{track['name']}» está bloqueada.")

    def get_media(self, media_id: str) -> dict:
        if media_id not in self.media:
            raise fail("unknown_media", "Ese medio no está en el proyecto.", media_id)
        return self.media[media_id]

    def has_clips(self) -> bool:
        # Dentro de un clip compuesto nunca es «el primer clip del proyecto» (no se adoptan sus ajustes).
        return self.scoped or any(t["clips"] for t in self.tracks)

    @property
    def captions(self) -> list[dict]:
        if self._captions is None:
            self._captions = copy.deepcopy(self.doc.get("captions") or [])
        return self._captions

    @captions.setter
    def captions(self, value: list[dict]) -> None:
        self._captions = value

    @property
    def captions_touched(self) -> bool:
        return self._captions is not None

    def result_doc(self) -> dict:
        new = dict(self.doc)
        new["settings"] = self.settings
        new["timeline"] = {**self.doc["timeline"], "tracks": self.tracks}
        if self.markers or "markers" in self.doc["timeline"]:
            new["timeline"]["markers"] = self.markers
        if self.captions_touched and (self.captions or "captions" in self.doc):
            new["captions"] = self.captions
        if self.caption_style is not None:
            new["caption_style"] = self.caption_style
        if self.versions or "versions" in self.doc:
            new["versions"] = self.versions
        if self.new_media or self.updated_media:
            new["media"] = [self.updated_media.get(m["id"], m) for m in self.doc["media"]] + self.new_media
        if self.media_folders or "media_folders" in self.doc:
            new["media_folders"] = self.media_folders
        if self.sequences or "sequences" in self.doc:
            new["sequences"] = self.sequences
        return new

    def sequence(self, sequence_id: str) -> dict:
        for seq in self.sequences:
            if seq["id"] == sequence_id:
                return seq
        raise fail("unknown_sequence", "Ese clip compuesto ya no existe.", sequence_id)


# ---- Utilidades -------------------------------------------------------------------------------------


def _sorted(track: dict) -> None:
    track["clips"].sort(key=lambda c: c["timeline_start"])


def _new_track(ctx: _Ctx, kind: str, name: str | None = None) -> dict:
    if kind not in EDITABLE_TRACK_KINDS:
        raise fail("bad_track_kind", f"Todavía no se pueden crear pistas de tipo «{kind}».")
    count = sum(1 for t in ctx.tracks if t["kind"] == kind) + 1
    return {
        "id": ctx.ids(),
        "kind": kind,
        "name": name or f"{TRACK_LABELS[kind]} {count}",
        "locked": False,
        "muted": False,
        "solo": False,
        "hidden": False,
        "volume_db": 0,
        "clips": [],
    }


def _insert_track(ctx: _Ctx, track: dict, index: int | None) -> None:
    if index is None:
        # Las pistas de vídeo y de gráficos nuevas van arriba (capa superior); el resto, al final.
        index = 0 if track["kind"] in ("video", "graphics") else len(ctx.tracks)
    ctx.tracks.insert(max(0, min(index, len(ctx.tracks))), track)


def _is_free(track: dict, start: int, end: int, ignore: set[str] | None = None) -> bool:
    return all(
        clip_end(c) <= start or c["timeline_start"] >= end
        for c in track["clips"]
        if not ignore or c["id"] not in ignore
    )


def _primary_kinds(media_kind: str) -> tuple[str, ...]:
    """Pistas en las que se coloca un medio cuando no se indica pista (un vídeo va a vídeo, no a una pista de audio)."""
    return ("video",) if media_kind in ("video", "image") else AUDIO_TRACK_KINDS


def _track_class(kind: str) -> str:
    return "sound" if kind in AUDIO_TRACK_KINDS else kind  # video, graphics o sound


def _int(args: dict, key: str, minimum: int | None = None) -> int:
    value = args.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise fail("bad_argument", f"Falta «{key}» o no es un tiempo válido.")
    if minimum is not None and value < minimum:
        raise fail("bad_argument", f"«{key}» no puede ser negativo.")
    return value


def _adopt_media_settings(ctx: _Ctx, media: dict) -> bool:
    """Si la línea de tiempo está vacía, el proyecto adopta fps y resolución del primer vídeo, salvo que el formato se
    eligiera al crearlo (`format_locked`)."""
    if ctx.settings.get("format_locked"):
        return False
    video = (media.get("probe") or {}).get("video")
    if media["kind"] != "video" or not video or not video.get("fps"):
        return False
    fps = video["fps"]
    rate = Fraction(fps["num"], fps["den"])
    if not 10 <= rate <= 120:
        return False
    w, h = video["width"], video["height"]
    if video.get("rotation") in (90, 270):
        w, h = h, w
    new = {"width": w - w % 2, "height": h - h % 2, "fps": {"num": fps["num"], "den": fps["den"]}}
    if all(ctx.settings[k] == v for k, v in new.items()):
        return False
    ctx.settings.update(new)
    return True


# ---- Pistas -----------------------------------------------------------------------------------------


def track_add(ctx: _Ctx, a: dict) -> str:
    track = _new_track(ctx, a.get("kind", "video"), a.get("name"))
    _insert_track(ctx, track, a.get("index"))
    ctx.info["track_id"] = track["id"]
    return f"Añadir pista {track['name']}"


def track_remove(ctx: _Ctx, a: dict) -> str:
    track = ctx.track(a["track_id"])
    ctx.assert_unlocked(track)
    ctx.tracks.remove(track)
    return f"Eliminar pista {track['name']}"


def track_update(ctx: _Ctx, a: dict) -> str:
    track = ctx.track(a["track_id"])  # se puede (des)bloquear una pista bloqueada
    changed = []
    for key in ("name", "locked", "muted", "solo", "hidden", "volume_db", "pan"):
        if key not in a:
            continue
        value = a[key]
        if key == "name":
            if not isinstance(value, str) or not value.strip():
                raise fail("bad_argument", "El nombre de la pista no puede estar vacío.")
            value = value.strip()
        elif key == "volume_db":
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise fail("bad_argument", "El volumen debe ser un número.")
            if not TRACK_VOLUME_RANGE[0] <= value <= TRACK_VOLUME_RANGE[1]:
                raise fail("bad_param", "El volumen de la pista está fuera de rango.")
        elif key == "pan":
            if isinstance(value, bool) or not isinstance(value, int | float) or not -1 <= value <= 1:
                raise fail("bad_param", "La panorámica de la pista debe estar entre −1 (izquierda) y 1 (derecha).")
        elif not isinstance(value, bool):
            raise fail("bad_argument", f"«{key}» debe ser sí o no.")
        track[key] = value
        changed.append(key)
    if not changed:
        raise fail("bad_argument", "No hay nada que cambiar en la pista.")
    names = {
        "name": "nombre",
        "locked": "bloqueo",
        "muted": "silencio",
        "solo": "solo",
        "hidden": "visibilidad",
        "volume_db": "volumen",
        "pan": "panorámica",
    }
    return f"Pista {track['name']}: {', '.join(names[k] for k in changed)}"


def track_move(ctx: _Ctx, a: dict) -> str:
    track = ctx.track(a["track_id"])
    ctx.tracks.remove(track)
    ctx.tracks.insert(max(0, min(_int(a, "index"), len(ctx.tracks))), track)
    return f"Mover pista {track['name']}"


# ---- Clips ------------------------------------------------------------------------------------------


def clip_add(ctx: _Ctx, a: dict) -> str:
    media = ctx.get_media(a["media_id"])
    if not ctx.has_clips() and a.get("adopt_settings", True):
        _adopt_media_settings(ctx, media)
    grid = ctx.grid

    start = grid.snap(_int(a, "start", 0))
    source_in = _int(a, "source_in", 0) if "source_in" in a else 0
    is_image = media["kind"] == "image"
    if is_image:
        source_in = 0
        default = DEFAULT_IMAGE_SECONDS * tb.FLICKS_PER_SECOND
    else:
        default = media.get("duration", 0) - source_in
    duration = grid.floor(a["duration"] if a.get("duration") else default)
    if duration < grid.frame:
        raise fail("bad_duration", "El clip es demasiado corto (menos de un fotograma).")
    if not is_image and source_in + duration > media.get("duration", 0):
        raise fail("out_of_media", "El clip se sale de la duración del medio.")

    mode = a.get("mode", "normal")
    if mode not in PLACE_MODES:
        raise fail("bad_argument", "El modo debe ser «normal», «insert» (insertar) u «overwrite» (sobrescribir).")
    primary = _primary_kinds(media["kind"])
    if a.get("track_id"):
        track = ctx.track(a["track_id"])
        ctx.assert_unlocked(track)
        if media["kind"] not in TRACK_ACCEPTS.get(track["kind"], set()):
            raise fail("incompatible", f"Una pista de {track['kind']} no admite medios de tipo {media['kind']}.")
    else:
        candidates = [t for t in ctx.tracks if t["kind"] in primary and not t.get("locked")]
        if mode == "normal":
            candidates = [t for t in candidates if _is_free(t, start, start + duration)]
        track = candidates[0] if candidates else None
        if track is None:
            track = _new_track(ctx, primary[0])
            _insert_track(ctx, track, None)
    _make_room(ctx, track, start, duration, mode, bool(a.get("all_tracks")))

    clip = {
        "id": ctx.ids(),
        "media_id": media["id"],
        "source_in": source_in,
        "timeline_start": start,
        "duration": duration,
        "speed": {"num": 1, "den": 1},
        "params": {},
        "origin": a.get("origin", "user"),
    }
    track["clips"].append(clip)
    _sorted(track)
    if a.get("link_with"):  # vincular con un clip que ya existe (p. ej. el audio externo con su vídeo), en el mismo paso
        partner_track, partner = ctx.unlocked_clip(a["link_with"])
        if partner_track is track:
            raise fail("bad_link", "Solo se pueden vincular clips de pistas distintas.")
        if partner["timeline_start"] >= clip_end(clip) or clip["timeline_start"] >= clip_end(partner):
            raise fail("bad_link", "Solo se pueden vincular clips que coinciden en el tiempo.")
        partner.setdefault("link", ctx.ids())
        clip["link"] = partner["link"]
    ctx.info.update(clip_id=clip["id"], track_id=track["id"])
    name = a.get("name") or "clip"
    if mode == "insert":
        return f"Insertar {name} en {track['name']}"
    if mode == "overwrite":
        return f"Sobrescribir con {name} en {track['name']}"
    return f"Añadir {name} a {track['name']}"


def clip_move(ctx: _Ctx, a: dict) -> str:
    items = list(a.get("items") or [{k: a[k] for k in ("clip_id", "start", "track_id") if k in a}])
    if not a.get("ignore_link"):
        # Los clips vinculados y los del mismo grupo se desplazan lo mismo, cada uno en su pista.
        listed = {it["clip_id"] for it in items}
        pending = list(items)
        while pending:
            item = pending.pop()
            _, clip = ctx.clip(item["clip_id"])
            delta = _int(item, "start", 0) - clip["timeline_start"]
            for _, other in _companions(ctx, clip):
                if other["id"] not in listed:
                    listed.add(other["id"])
                    follower = {"clip_id": other["id"], "start": other["timeline_start"] + delta}
                    items.append(follower)
                    pending.append(follower)
    moved: list[tuple[dict, dict, dict]] = []
    for item in items:
        track, clip = ctx.unlocked_clip(item["clip_id"])
        dest = ctx.track(item["track_id"]) if item.get("track_id") else track
        ctx.assert_unlocked(dest)
        if _track_class(dest["kind"]) != _track_class(track["kind"]):
            raise fail("incompatible", "Un clip no puede pasar de una pista de imagen a una de sonido ni al revés.")
        moved.append((track, clip, dest))
    # Se retiran todos y se recolocan: así un bloque se mueve junto aunque se solape con sus posiciones previas.
    for track, clip, _ in moved:
        track["clips"].remove(clip)
    for (_, clip, dest), item in zip(moved, items, strict=True):
        media = ctx.media.get(clip.get("media_id"))
        if clip.get("scene") is not None and dest["kind"] != "graphics":
            raise fail("incompatible", "Los gráficos solo van en pistas de gráficos.")
        if media and media["kind"] not in TRACK_ACCEPTS.get(dest["kind"], set()):
            raise fail("incompatible", f"Una pista de {dest['kind']} no admite medios de tipo {media['kind']}.")
        clip["timeline_start"] = ctx.grid.snap(_int(item, "start", 0))
        dest["clips"].append(clip)
        _sorted(dest)
    return "Mover clip" if len(moved) == 1 else f"Mover {len(moved)} clips"


def clip_trim(ctx: _Ctx, a: dict) -> str:
    track, clip = ctx.unlocked_clip(a["clip_id"])
    edge = a.get("edge")
    t = ctx.grid.snap(_int(a, "time", 0))
    if edge not in ("start", "end"):
        raise fail("bad_argument", "El borde a recortar debe ser «start» o «end».")
    delta = t - (clip["timeline_start"] if edge == "start" else clip_end(clip))
    partners = [] if a.get("ignore_link") else _partners(ctx, clip)
    label = _trim_one(ctx, track, clip, edge, t)
    for p_track, partner in partners:  # el mismo recorte, en cada clip vinculado
        ctx.assert_unlocked(p_track)
        edge_time = partner["timeline_start"] if edge == "start" else clip_end(partner)
        _trim_one(ctx, p_track, partner, edge, edge_time + delta)
    return label


def _trim_one(ctx: _Ctx, track: dict, clip: dict, edge: str, t: int) -> str:
    grid = ctx.grid
    media = ctx.media.get(clip.get("media_id"))
    is_image = bool(media) and media["kind"] == "image"
    if edge == "start":
        delta = t - clip["timeline_start"]
        if clip["duration"] - delta < grid.frame:
            raise fail("bad_duration", "El clip no puede quedar con menos de un fotograma.")
        if not is_image and clip["source_in"] + int(delta * speed_of(clip)) < 0:
            raise fail("out_of_media", "No hay más material antes del inicio del clip.")
        _reslice_automation(clip, delta, clip["duration"])
        clip["timeline_start"] = t
        clip["duration"] -= delta
        if not is_image:
            clip["source_in"] += int(delta * speed_of(clip))
        label = "Recortar inicio"
    elif edge == "end":
        duration = t - clip["timeline_start"]
        if duration < grid.frame:
            raise fail("bad_duration", "El clip no puede quedar con menos de un fotograma.")
        if duration < clip["duration"]:
            _reslice_automation(clip, 0, duration)
        clip["duration"] = duration
        if media is not None and not is_image and clip["source_in"] + source_span(clip) > media.get("duration", 0):
            raise fail("out_of_media", "No hay más material después del final del clip.")
        seq_end = tracks_end(ctx.sequence(clip["sequence"])["tracks"]) if clip.get("sequence") else None
        if seq_end is not None and clip["source_in"] + source_span(clip) > seq_end:
            raise fail("out_of_media", "No hay más montaje después del final del clip compuesto.")
        label = "Recortar final"
    else:
        raise fail("bad_argument", "El borde a recortar debe ser «start» o «end».")
    _sorted(track)
    return label


def _reslice_automation(clip: dict, start: int, end: int) -> None:
    """Deja en el clip solo la parte de su automatización que cae en [start, end] (tiempo del clip, antes del cambio),
    desplazada a cero. Así los keyframes siguen a la imagen/el sonido al dividir, recortar o cortar. Los keyframes
    propios guardados por las animaciones se recortan igual; los de las animaciones se regeneran al final (ADR-0018)."""
    animations.slice_base(clip, start, end)
    auto = clip.get("automation")
    if not auto:
        return
    sliced = {k: automation.slice_points(v, start, end) for k, v in auto.items()}
    sliced = {k: v for k, v in sliced.items() if v}
    if sliced:
        clip["automation"] = sliced
    else:
        clip.pop("automation", None)


def _split_one(ctx: _Ctx, track: dict, clip: dict, t: int) -> str:
    grid = ctx.grid
    if not clip["timeline_start"] + grid.frame <= t <= clip_end(clip) - grid.frame:
        raise fail("bad_split", "El punto de corte debe estar dentro del clip, a un fotograma de sus bordes.")
    left_duration = t - clip["timeline_start"]
    right = copy.deepcopy(clip)
    _reslice_automation(right, left_duration, clip["duration"])
    _reslice_automation(clip, 0, left_duration)
    right["id"] = ctx.ids()
    right.pop("transition", None)  # la transición de entrada es del principio del clip
    right["timeline_start"] = t
    right["duration"] = clip_end(clip) - t
    media = ctx.media.get(clip.get("media_id"))
    if not media or media["kind"] != "image":
        right["source_in"] = clip["source_in"] + int(left_duration * speed_of(clip))
    clip["duration"] = left_duration
    # Los fundidos se reparten: la entrada queda a la izquierda y la salida a la derecha.
    if "fade_out" in clip.get("params", {}):
        del clip["params"]["fade_out"]
    if "fade_in" in right.get("params", {}):
        del right["params"]["fade_in"]
    if clip.get("animations"):  # igual con las animaciones: la entrada, a la izquierda; la salida, a la derecha
        animations.set_slot(clip, "out", None)
        animations.set_slot(right, "in", None)
    track["clips"].append(right)
    _sorted(track)
    return right["id"]


def clip_split(ctx: _Ctx, a: dict) -> str:
    t = ctx.grid.snap(_int(a, "time", 0))
    if a.get("clip_ids"):
        targets = [ctx.unlocked_clip(cid) for cid in a["clip_ids"]]
        if not a.get("ignore_link"):  # también se dividen los clips vinculados que cruzan el punto de corte
            chosen = {c["id"] for _, c in targets}
            for _, clip in list(targets):
                for p_track, partner in _partners(ctx, clip):
                    if partner["id"] not in chosen and partner["timeline_start"] < t < clip_end(partner):
                        ctx.assert_unlocked(p_track)
                        chosen.add(partner["id"])
                        targets.append((p_track, partner))
    else:
        targets = [
            (tr, c)
            for tr in ctx.tracks
            if not tr.get("locked")
            for c in tr["clips"]
            if c["timeline_start"] < t < clip_end(c)
        ]
    if not targets:
        raise fail("nothing_to_split", "No hay ningún clip bajo el cabezal para dividir.")
    created = [_split_one(ctx, track, clip, t) for track, clip in targets]
    ctx.info["clip_ids"] = created
    return "Dividir clip" if len(created) == 1 else f"Dividir {len(created)} clips"


def clip_delete(ctx: _Ctx, a: dict) -> str:
    ids = set(a.get("clip_ids") or [])
    if not ids:
        raise fail("bad_argument", "No hay clips seleccionados.")
    ripple = bool(a.get("ripple"))
    if not a.get("ignore_link"):  # también los vinculados y los del mismo grupo
        ids = set(_with_companions(ctx, sorted(ids)))
    for cid in ids:
        ctx.unlocked_clip(cid)
    shifts: dict[str, int] = {}
    for track in ctx.tracks:
        removed = [c for c in track["clips"] if c["id"] in ids]
        if not removed:
            continue
        remaining = [c for c in track["clips"] if c["id"] not in ids]
        if ripple:
            for c in remaining:
                shifts[c["id"]] = sum(r["duration"] for r in removed if r["timeline_start"] < c["timeline_start"])
        track["clips"] = remaining
    if ripple:
        _shift_clips(ctx, {cid: -s for cid, s in shifts.items()})
    return ("Eliminar y cerrar hueco" if ripple else "Eliminar") + (" clip" if len(ids) == 1 else f" {len(ids)} clips")


def _shift_clips(ctx: _Ctx, deltas: dict[str, int]) -> None:
    """Desplaza clips (id → flicks, con signo) manteniendo juntos los vinculados: cada grupo vinculado (un video y su
    audio separado) se mueve lo mismo que su clip de la pista más alta, aunque esté en una pista que no se tocó. Antes,
    al cerrar o abrir un hueco, cada pista se desplazaba por separado y el audio separado se quedaba en su sitio,
    descuadrado y sin sonido bajo el video (informe del usuario)."""
    order = [(ti, c) for ti, t in enumerate(ctx.tracks) for c in t["clips"]]
    group_delta: dict[str, int] = {}
    for _ti, c in order:  # la primera pista (la más alta) manda en cada grupo
        if c.get("link") and c["link"] not in group_delta and deltas.get(c["id"]):
            group_delta[c["link"]] = deltas[c["id"]]
    by_link: set[int] = set()  # pistas con algún clip movido solo por ir vinculado
    for ti, c in order:
        delta = group_delta.get(c["link"], deltas.get(c["id"], 0)) if c.get("link") else deltas.get(c["id"], 0)
        if not delta:
            continue
        if delta != deltas.get(c["id"], 0):
            by_link.add(ti)
        c["timeline_start"] += delta
    # Se comprueba al final (con todo ya desplazado): mover el audio vinculado puede hacerlo chocar en su pista.
    for ti in by_link:
        track = ctx.tracks[ti]
        clips = sorted(track["clips"], key=lambda c: c["timeline_start"])
        if any(c["timeline_start"] < 0 for c in clips) or any(
            a["timeline_start"] + a["duration"] > b["timeline_start"] for a, b in zip(clips, clips[1:], strict=False)
        ):
            raise fail(
                "linked_overlap",
                f"No se puede: el clip vinculado de «{track['name']}» chocaría con otro clip de esa pista al moverse con "
                "su video. Hazlo sin cerrar el hueco o mueve antes ese clip.",
            )


def _normalize_ranges(ctx: _Ctx, raw: object) -> list[tuple[int, int]]:
    """Rangos [inicio, fin) de la línea de tiempo ajustados a fotogramas, ordenados y sin solapes."""
    if not isinstance(raw, list) or not raw:
        raise fail("bad_argument", "Indica al menos un rango a quitar.")
    grid = ctx.grid
    ranges = []
    for r in raw:
        if not isinstance(r, dict):
            raise fail("bad_argument", "Cada rango necesita «start» y «end».")
        start, end = grid.snap(_int(r, "start", 0)), grid.snap(_int(r, "end", 0))
        if end - start < grid.frame:
            raise fail("bad_range", "Un rango a quitar debe durar al menos un fotograma.")
        ranges.append((start, end))
    ranges.sort()
    merged = [ranges[0]]
    for start, end in ranges[1:]:
        if start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _cut_clip(ctx: _Ctx, clip: dict, ranges: list[tuple[int, int]], ripple: bool, is_image: bool) -> list[dict]:
    """Trozos de `clip` que sobreviven a quitar `ranges`. El primero conserva el id; los demás reciben uno nuevo."""
    pieces: list[tuple[int, int]] = []  # (inicio, fin) en la línea de tiempo antes de cerrar huecos
    cursor, end = clip["timeline_start"], clip_end(clip)
    for r_start, r_end in ranges:
        if r_end <= cursor:
            continue
        if r_start >= end:
            break
        if r_start > cursor:
            pieces.append((cursor, r_start))
        cursor = max(cursor, r_end)
    if cursor < end:
        pieces.append((cursor, end))
    frame = ctx.grid.frame
    pieces = [(a, b) for a, b in pieces if b - a >= frame]
    sp = clip.get("speed") or {"num": 1, "den": 1}
    speed = Fraction(sp["num"], sp["den"])
    out = []
    for i, (a, b) in enumerate(pieces):
        piece = copy.deepcopy(clip)
        piece["id"] = clip["id"] if i == 0 else ctx.ids()
        if not is_image:
            piece["source_in"] = clip["source_in"] + int((a - clip["timeline_start"]) * speed)
        piece["duration"] = b - a
        _reslice_automation(piece, a - clip["timeline_start"], b - clip["timeline_start"])
        shift = sum(min(r_end, a) - r_start for r_start, r_end in ranges if r_start < a) if ripple else 0
        piece["timeline_start"] = a - shift
        params = piece.get("params") or {}
        if i > 0:
            piece.pop("transition", None)
            params.pop("fade_in", None)
            if piece.get("animations"):
                animations.set_slot(piece, "in", None)
        if i < len(pieces) - 1:
            params.pop("fade_out", None)
            if piece.get("animations"):
                animations.set_slot(piece, "out", None)
        out.append(piece)
    return out


def timeline_remove_ranges(ctx: _Ctx, a: dict) -> str:
    """Quita rangos de TODAS las pistas a la vez (mantiene la sincronía entre audio y video) y, por defecto,
    cierra los huecos. Es la operación sobre la que se aplican los planes de edición: un solo paso deshacible."""
    ranges = _normalize_ranges(ctx, a.get("ranges"))
    ripple = a.get("ripple", True)
    touched = 0
    for track in ctx.tracks:
        affected = {
            c["id"]
            for c in track["clips"]
            if any(r_start < clip_end(c) and r_end > c["timeline_start"] for r_start, r_end in ranges)
        }
        shifts = ripple and any(c["timeline_start"] >= ranges[0][0] for c in track["clips"])
        if not affected and not shifts:
            continue
        ctx.assert_unlocked(track)
        rebuilt: list[dict] = []
        for clip in track["clips"]:
            media = ctx.media.get(clip.get("media_id"))
            is_image = bool(media) and media["kind"] == "image"
            if clip["id"] in affected:
                rebuilt += _cut_clip(ctx, clip, ranges, ripple, is_image)
                touched += 1
            elif ripple:
                moved = copy.deepcopy(clip)
                moved["timeline_start"] -= sum(
                    min(r_end, clip["timeline_start"]) - r_start
                    for r_start, r_end in ranges
                    if r_start < clip["timeline_start"]
                )
                rebuilt.append(moved)
            else:
                rebuilt.append(clip)
        track["clips"] = rebuilt
        _sorted(track)
    if not touched:
        raise fail("nothing_to_remove", "Ninguno de los rangos contiene material del montaje.")
    ctx.info["removed_flicks"] = sum(e - s for s, e in ranges)
    ctx.info["ranges"] = len(ranges)
    label = a.get("label")
    if isinstance(label, str) and label.strip():
        return label.strip()
    return f"Quitar {len(ranges)} tramo{'s' if len(ranges) > 1 else ''}"


# ---- Vínculos y colocación: insertar y sobrescribir (Fase 10) -------------------------------------------------------

PLACE_MODES = ("normal", "insert", "overwrite")


def _partners(ctx: _Ctx, clip: dict) -> list[tuple[dict, dict]]:
    """Clips vinculados a `clip` (mismo `link`), con su pista. Sin vínculo, ninguno."""
    link = clip.get("link")
    if not link:
        return []
    return [(t, c) for t in ctx.tracks for c in t["clips"] if c.get("link") == link and c is not clip]


def _companions(ctx: _Ctx, clip: dict) -> list[tuple[dict, dict]]:
    """Clips que se mueven, se eliminan y se copian con `clip`: los vinculados (`link`) y los de su grupo (`group`)."""
    group = clip.get("group")
    grouped = [(t, c) for t in ctx.tracks for c in t["clips"] if group and c.get("group") == group and c is not clip]
    return list({c["id"]: (t, c) for t, c in _partners(ctx, clip) + grouped}.values())


def _with_companions(ctx: _Ctx, ids: list[str]) -> list[str]:
    """`ids` más todo lo que va con ellos, siguiendo vínculos y grupos en cadena (el audio vinculado a un clip agrupado
    también va)."""
    found = list(dict.fromkeys(ids))
    seen = set(found)
    pending = list(found)
    while pending:
        _, clip = ctx.clip(pending.pop())
        for _, other in _companions(ctx, clip):
            if other["id"] not in seen:
                seen.add(other["id"])
                found.append(other["id"])
                pending.append(other["id"])
    return found


def _refuse_linked(clip: dict, what: str) -> None:
    if clip.get("link"):
        raise fail(
            "linked",
            f"Este clip está vinculado a su audio (o a su imagen): desvincúlalo para {what}. "
            "Después puedes volver a vincularlos.",
        )


def _split_at(ctx: _Ctx, track: dict, t: int) -> str | None:
    """Divide el clip de la pista que cruza `t` (si lo hay) y devuelve el id de la mitad derecha."""
    for clip in list(track["clips"]):
        if clip["timeline_start"] < t < clip_end(clip):
            return _split_one(ctx, track, clip, t)
    return None


def _clear_range(ctx: _Ctx, track: dict, start: int, end: int) -> None:
    """Sobrescribir: quita de la pista lo que haya en [start, end) sin desplazar nada (recorta o parte los clips)."""
    rebuilt: list[dict] = []
    for clip in track["clips"]:
        if clip["timeline_start"] < end and clip_end(clip) > start:
            media = ctx.media.get(clip.get("media_id"))
            rebuilt += _cut_clip(ctx, clip, [(start, end)], False, bool(media) and media["kind"] == "image")
        else:
            rebuilt.append(clip)
    track["clips"] = rebuilt
    _sorted(track)


def _open_gap(ctx: _Ctx, track: dict, t: int, length: int, all_tracks: bool) -> None:
    """Insertar: abre un hueco de `length` en `t` dividiendo el clip que lo cruza y desplazando lo que viene detrás, en la
    pista de destino (o en todas las pistas desbloqueadas con `all_tracks`). Los clips vinculados a los desplazados se
    desplazan con ellos aunque estén en otra pista, para no perder la sincronía."""
    targets = [tr for tr in ctx.tracks if not tr.get("locked")] if all_tracks else [track]
    target_ids = {tr["id"] for tr in targets}
    shifted: dict[str, tuple[dict, dict]] = {}
    for tr in targets:
        _split_at(ctx, tr, t)
        shifted.update({c["id"]: (tr, c) for c in tr["clips"] if c["timeline_start"] >= t})
    pending = list(shifted.values())
    while pending:
        _, clip = pending.pop()
        for p_track, partner in _partners(ctx, clip):
            if partner["id"] in shifted or p_track["id"] in target_ids:
                continue
            ctx.assert_unlocked(p_track)
            if partner["timeline_start"] < t:
                right_id = _split_one(ctx, p_track, partner, t)
                partner = next(c for c in p_track["clips"] if c["id"] == right_id)
            shifted[partner["id"]] = (p_track, partner)
            pending.append((p_track, partner))
    for _, clip in shifted.values():
        clip["timeline_start"] += length
    for tr in {id(tr): tr for tr, _ in shifted.values()}.values():
        _sorted(tr)
        if tr["id"] not in target_ids and any(
            clip_end(a) > b["timeline_start"] for a, b in zip(tr["clips"], tr["clips"][1:], strict=False)
        ):
            raise fail(
                "overlap",
                f"Al insertar, un clip vinculado chocaría con otro de la pista «{tr['name']}». "
                "Inserta en todas las pistas o desvincula el clip.",
            )


def _make_room(ctx: _Ctx, track: dict, start: int, duration: int, mode: str, all_tracks: bool) -> None:
    if mode == "insert":
        _open_gap(ctx, track, start, duration, all_tracks)
    elif mode == "overwrite":
        _clear_range(ctx, track, start, start + duration)
    elif not _is_free(track, start, start + duration):
        raise fail("overlap", "Ya hay otro clip en ese punto de la pista. Usa «insertar» o «sobrescribir».")


def _normalize_links(ctx: _Ctx) -> None:
    """Tras cada operación, un vínculo agrupa solo clips que coinciden en el tiempo: al dividir o cortar un par vinculado
    quedan varios pares, y cada uno recibe su propio vínculo; un clip que se queda solo deja de estar vinculado."""
    groups: dict[str, list[dict]] = {}
    for track in ctx.tracks:
        for clip in track["clips"]:
            if clip.get("link"):
                groups.setdefault(clip["link"], []).append(clip)
    for link in sorted(groups):
        members = sorted(groups[link], key=lambda c: (c["timeline_start"], c["id"]))
        components: list[list[dict]] = []
        reach = -1
        for clip in members:
            if components and clip["timeline_start"] < reach:
                components[-1].append(clip)
                reach = max(reach, clip_end(clip))
            else:
                components.append([clip])
                reach = clip_end(clip)
        kept = False
        for comp in components:
            if len(comp) == 1:
                comp[0].pop("link", None)
                continue
            new = link if not kept else ctx.ids()
            kept = True
            for clip in comp:
                clip["link"] = new


AUDIO_PARAM_KEYS = (
    "volume_db", "highpass_hz", "lowpass_hz", "hum_hz", "hum_harmonics", "denoise_db", "denoise_floor_db",
    "eq_low_db", "eq_mid_db", "eq_high_db", "eq_bands", "comp_ratio", "comp_threshold_db", "comp_attack_ms",
    "comp_release_ms", "comp_makeup_db", "audio_from", "pan", "voice_fx",
)  # fmt: skip


def clip_detach_audio(ctx: _Ctx, a: dict) -> str:
    """Separa el audio de clips de vídeo: crea en una pista de audio un clip del mismo medio y tramo (solo su sonido) con
    los ajustes de audio del clip, silencia el del vídeo y deja los dos vinculados."""
    ids = a.get("clip_ids") or ([a["clip_id"]] if a.get("clip_id") else [])
    if not ids:
        raise fail("bad_argument", "Elige al menos un clip de vídeo.")
    dest = ctx.track(a["track_id"]) if a.get("track_id") else None
    if dest is not None:
        ctx.assert_unlocked(dest)
        if dest["kind"] not in AUDIO_TRACK_KINDS:
            raise fail("incompatible", "El audio separado debe ir a una pista de audio, música o voz.")
    created: list[str] = []
    for cid in ids:
        track, clip = ctx.unlocked_clip(cid)
        media = ctx.media.get(clip.get("media_id"))
        params = clip.get("params") or {}
        if track["kind"] != "video" or media is None or media["kind"] != "video":
            raise fail("bad_argument", "Solo se puede separar el audio de un clip de vídeo.")
        if not (media.get("probe") or {}).get("audio"):
            raise fail("no_audio", "Este vídeo no tiene sonido.")
        if speed_of(clip) == 0:
            raise fail("no_audio", "Un fotograma congelado no tiene sonido.")
        if clip.get("ramp"):
            raise fail("ramp_member", "Este clip es un escalón de una rampa de velocidad: quita la rampa primero.")
        if params.get("mute_audio"):
            raise fail("no_audio", "El audio de este clip está silenciado o ya se separó.")
        if clip.get("link"):
            raise fail("linked", "Este clip ya está vinculado a otro: desvincúlalo primero.")
        start, end = clip["timeline_start"], clip_end(clip)
        target = dest or next(
            (t for t in ctx.tracks if t["kind"] == "audio" and not t.get("locked") and _is_free(t, start, end)), None
        )
        if target is None:
            target = _new_track(ctx, "audio")
            _insert_track(ctx, target, None)
        elif not _is_free(target, start, end):
            raise fail("overlap", f"La pista «{target['name']}» ya tiene otro clip en ese tramo.")
        link = ctx.ids()
        audio_params = {k: v for k, v in params.items() if k in AUDIO_PARAM_KEYS or k in ("fade_in", "fade_out")}
        audio_clip = {
            "id": ctx.ids(),
            "media_id": clip["media_id"],
            "source_in": clip["source_in"],
            "timeline_start": start,
            "duration": clip["duration"],
            "speed": copy.deepcopy(clip.get("speed") or {"num": 1, "den": 1}),
            "params": audio_params,
            "origin": "user",
            "link": link,
        }
        if clip.get("name"):
            audio_clip["name"] = clip["name"]
        auto = dict(clip.get("automation") or {})
        if "volume_db" in auto:
            audio_clip["automation"] = {"volume_db": auto.pop("volume_db")}
            if auto:
                clip["automation"] = auto
            else:
                clip.pop("automation", None)
        clip["params"] = {k: v for k, v in params.items() if k not in AUDIO_PARAM_KEYS} | {"mute_audio": True}
        clip["link"] = link
        target["clips"].append(audio_clip)
        _sorted(target)
        created.append(audio_clip["id"])
    ctx.info["clip_ids"] = created
    return "Separar el audio" if len(created) == 1 else f"Separar el audio de {len(created)} clips"


def clip_link(ctx: _Ctx, a: dict) -> str:
    """Vincula clips de pistas distintas que coinciden en el tiempo (p. ej. una imagen y su sonido grabado aparte)."""
    ids = list(dict.fromkeys(a.get("clip_ids") or []))
    if len(ids) < 2:
        raise fail("bad_argument", "Elige al menos dos clips para vincularlos.")
    found = [ctx.unlocked_clip(cid) for cid in ids]
    if len({t["id"] for t, _ in found}) < len(found):
        raise fail("bad_link", "Solo se pueden vincular clips de pistas distintas.")
    clips = sorted((c for _, c in found), key=lambda c: c["timeline_start"])
    reach = clip_end(clips[0])
    for clip in clips[1:]:
        if clip["timeline_start"] >= reach:
            raise fail("bad_link", "Solo se pueden vincular clips que coinciden en el tiempo.")
        reach = max(reach, clip_end(clip))
    link = ctx.ids()
    for _, clip in found:
        for _, partner in _partners(ctx, clip):  # los que estaban vinculados a ellos se quedan en el grupo nuevo
            partner["link"] = link
        clip["link"] = link
    return f"Vincular {len(ids)} clips"


def clip_group(ctx: _Ctx, a: dict) -> str:
    """Agrupa clips (de cualquier pista y momento): se seleccionan, mueven, copian y eliminan juntos. Los grupos a los que
    ya pertenecían se funden en el nuevo."""
    ids = list(dict.fromkeys(a.get("clip_ids") or []))
    if len(ids) < 2:
        raise fail("bad_argument", "Elige al menos dos clips para agruparlos.")
    found = [ctx.unlocked_clip(cid)[1] for cid in ids]
    old = {c["group"] for c in found if c.get("group")}
    group = ctx.ids()
    for track in ctx.tracks:
        for clip in track["clips"]:
            if clip["id"] in ids or clip.get("group") in old:
                ctx.assert_unlocked(track)
                clip["group"] = group
    ctx.info["group"] = group
    return f"Agrupar {sum(1 for t in ctx.tracks for c in t['clips'] if c.get('group') == group)} clips"


def clip_ungroup(ctx: _Ctx, a: dict) -> str:
    groups = {ctx.clip(cid)[1].get("group") for cid in a.get("clip_ids") or []} - {None}
    if not groups:
        raise fail("no_change", "Esos clips no están agrupados.")
    count = 0
    for track in ctx.tracks:
        for clip in track["clips"]:
            if clip.get("group") in groups:
                ctx.assert_unlocked(track)
                del clip["group"]
                count += 1
    return f"Desagrupar {count} clips"


SPLIT_SCREEN_LAYOUTS: dict[str, tuple[str, list[dict[str, float]]]] = {
    "2h": (
        "Pantalla dividida (2 lado a lado)",
        [
            {"x": -0.25, "y": 0.0, "scale": 1.0, "crop_left": 0.25, "crop_right": 0.25, "crop_top": 0.0, "crop_bottom": 0.0},
            {"x": 0.25, "y": 0.0, "scale": 1.0, "crop_left": 0.25, "crop_right": 0.25, "crop_top": 0.0, "crop_bottom": 0.0},
        ],
    ),
    "2v": (
        "Pantalla dividida (2 arriba y abajo)",
        [
            {"x": 0.0, "y": -0.25, "scale": 1.0, "crop_left": 0.0, "crop_right": 0.0, "crop_top": 0.25, "crop_bottom": 0.25},
            {"x": 0.0, "y": 0.25, "scale": 1.0, "crop_left": 0.0, "crop_right": 0.0, "crop_top": 0.25, "crop_bottom": 0.25},
        ],
    ),
    "3L": (
        "Pantalla dividida (3 paneles: 1 izq. + 2 der.)",
        [
            {"x": -0.25, "y": 0.0, "scale": 1.0, "crop_left": 0.25, "crop_right": 0.25, "crop_top": 0.0, "crop_bottom": 0.0},
            {"x": 0.25, "y": -0.25, "scale": 0.5, "crop_left": 0.0, "crop_right": 0.0, "crop_top": 0.0, "crop_bottom": 0.0},
            {"x": 0.25, "y": 0.25, "scale": 0.5, "crop_left": 0.0, "crop_right": 0.0, "crop_top": 0.0, "crop_bottom": 0.0},
        ],
    ),
    "4grid": (
        "Pantalla dividida (cuadrícula 2×2)",
        [
            {"x": -0.25, "y": -0.25, "scale": 0.5, "crop_left": 0.0, "crop_right": 0.0, "crop_top": 0.0, "crop_bottom": 0.0},
            {"x": 0.25, "y": -0.25, "scale": 0.5, "crop_left": 0.0, "crop_right": 0.0, "crop_top": 0.0, "crop_bottom": 0.0},
            {"x": -0.25, "y": 0.25, "scale": 0.5, "crop_left": 0.0, "crop_right": 0.0, "crop_top": 0.0, "crop_bottom": 0.0},
            {"x": 0.25, "y": 0.25, "scale": 0.5, "crop_left": 0.0, "crop_right": 0.0, "crop_top": 0.0, "crop_bottom": 0.0},
        ],
    ),
}
_SPLIT_SCREEN_KEYS = ("x", "y", "scale", "crop_left", "crop_right", "crop_top", "crop_bottom")


def clip_split_screen(ctx: _Ctx, a: dict) -> str:
    """Dispone de 2 a 4 clips visuales en una plantilla de pantalla dividida («2h», «2v», «3L», «4grid») o restablece su
    encuadre («reset»). Con `align=True` (por defecto), los apila en el mismo instante sobre pistas de vídeo distintas y
    los agrupa para moverlos juntos."""
    ids = list(dict.fromkeys(a.get("clip_ids") or []))
    layout = a.get("layout")
    if not ids:
        raise fail("bad_argument", "Elige los clips para la pantalla dividida.")
    items = [ctx.unlocked_clip(cid) for cid in ids]
    for track, clip in items:
        media = ctx.media.get(clip.get("media_id"))
        if track["kind"] != "video" or media is None or media["kind"] not in ("video", "image"):
            raise fail("bad_argument", "La pantalla dividida solo admite clips de vídeo o imagen en pistas de vídeo.")
    if layout == "reset":
        for _, clip in items:
            params = dict(clip.get("params") or {})
            for k in _SPLIT_SCREEN_KEYS:
                params.pop(k, None)
            clip["params"] = params
        return "Restablecer pantalla completa"
    if layout not in SPLIT_SCREEN_LAYOUTS:
        raise fail("bad_argument", f"Diseño de pantalla dividida no válido: {layout}.")
    label, slots = SPLIT_SCREEN_LAYOUTS[layout]
    if len(items) != len(slots):
        raise fail("bad_argument", f"El diseño «{layout}» requiere exactamente {len(slots)} clips.")
    # Un grupo con clips fuera de la selección se rompería sin avisar: se pide desagrupar antes.
    chosen = set(ids)
    for _, clip in items:
        group = clip.get("group")
        if group and any(c.get("group") == group and c["id"] not in chosen for t in ctx.tracks for c in t["clips"]):
            raise fail("grouped", "Un clip está agrupado con otros que no has elegido: desagrúpalo antes de la pantalla dividida.")
    if a.get("align", True):
        target_start = min(c["timeline_start"] for _, c in items)
        need_realign = len({t["id"] for t, _ in items}) < len(items) or any(
            c["timeline_start"] != target_start for _, c in items
        )
        if need_realign:
            for tr, clip in items:
                tr["clips"] = [c for c in tr["clips"] if c is not clip]
            used_tracks: set[str] = set()
            for orig_track, clip in items:
                dur = clip["duration"]
                if (
                    orig_track["id"] not in used_tracks
                    and not orig_track.get("locked")
                    and _is_free(orig_track, target_start, target_start + dur)
                ):
                    dest = orig_track
                else:
                    dest = next(
                        (
                            t
                            for t in ctx.tracks
                            if t["kind"] == "video"
                            and not t.get("locked")
                            and t["id"] not in used_tracks
                            and _is_free(t, target_start, target_start + dur)
                        ),
                        None,
                    )
                    if dest is None:
                        dest = _new_track(ctx, "video")
                        _insert_track(ctx, dest, None)
                used_tracks.add(dest["id"])
                delta = target_start - clip["timeline_start"]
                clip["timeline_start"] = target_start
                clip.pop("transition", None)
                dest["clips"].append(clip)
                _sorted(dest)
                # Lo vinculado (p. ej. su audio separado o sincronizado) se mueve lo mismo: si no, quedaría desincronizado.
                for p_track, partner in _partners(ctx, clip):
                    if partner["id"] in chosen or not delta:
                        continue
                    ctx.assert_unlocked(p_track)
                    start = partner["timeline_start"] + delta
                    p_track["clips"] = [c for c in p_track["clips"] if c is not partner]
                    if start < 0 or not _is_free(p_track, start, start + partner["duration"]):
                        raise fail("overlap", f"El clip vinculado de la pista «{p_track['name']}» no cabe en el momento nuevo: "
                                              "haz sitio o desvincúlalo antes.")  # fmt: skip
                    partner["timeline_start"] = start
                    p_track["clips"].append(partner)
                    _sorted(p_track)
    group = ctx.ids()
    for (_, clip), slot in zip(items, slots, strict=True):
        params = dict(clip.get("params") or {})
        for k in ("zoom", "focus_x", "focus_y"):
            params.pop(k, None)
        if clip.get("automation"):
            clip["automation"].pop("zoom", None)
            if not clip["automation"]:
                clip.pop("automation", None)
        for k, v in slot.items():
            default = 1.0 if k == "scale" else 0.0
            if v == default:
                params.pop(k, None)
            else:
                params[k] = v
        clip["params"] = params
        clip["group"] = group
    ctx.info["group"] = group
    ctx.info["clip_ids"] = ids
    return label


def _normalize_groups(ctx: _Ctx) -> None:
    """Un grupo con un solo clip (los demás se eliminaron) deja de serlo."""
    members: dict[str, list[dict]] = {}
    for track in ctx.tracks:
        for clip in track["clips"]:
            if clip.get("group"):
                members.setdefault(clip["group"], []).append(clip)
    for clips in members.values():
        if len(clips) == 1:
            del clips[0]["group"]


def clip_unlink(ctx: _Ctx, a: dict) -> str:
    ids = a.get("clip_ids") or []
    links = {ctx.clip(cid)[1].get("link") for cid in ids} - {None}
    if not links:
        raise fail("no_change", "Esos clips no están vinculados.")
    count = 0
    for track in ctx.tracks:
        for clip in track["clips"]:
            if clip.get("link") in links:
                ctx.assert_unlocked(track)
                del clip["link"]
                count += 1
    return f"Desvincular {count} clips"


def clip_paste(ctx: _Ctx, a: dict) -> str:
    """Pega clips copiados (`items`: [{clip, track_id}]) a partir de `time`, conservando sus distancias. Cada uno vuelve a
    su pista si existe y lo admite; si no, a la primera compatible (o a una nueva). Los vínculos y rampas entre los
    clips pegados se conservan con identificadores nuevos."""
    items = a.get("items")
    if not isinstance(items, list) or not items or any(not isinstance(i, dict) or "clip" not in i for i in items):
        raise fail("bad_argument", "No hay nada que pegar.")
    mode = a.get("mode", "normal")
    if mode not in PLACE_MODES:
        raise fail("bad_argument", "El modo debe ser «normal», «insert» (insertar) u «overwrite» (sobrescribir).")
    grid = ctx.grid
    time = grid.snap(_int(a, "time", 0))
    sources = sorted(items, key=lambda i: i["clip"].get("timeline_start", 0))
    base = sources[0]["clip"].get("timeline_start", 0)
    remap: dict[tuple[str, str], str] = {}

    def renamed(kind: str, old: str) -> str:
        if (kind, old) not in remap:
            remap[(kind, old)] = ctx.ids()
        return remap[(kind, old)]

    placed: list[tuple[dict, dict]] = []
    for item in sources:
        src = item["clip"]
        if not isinstance(src.get("duration"), int) or not isinstance(src.get("timeline_start"), int):
            raise fail("bad_argument", "Un clip copiado no tiene el formato esperado.")
        clip = copy.deepcopy(src)
        clip["id"] = ctx.ids()
        clip["timeline_start"] = grid.snap(time + src["timeline_start"] - base)
        clip.pop("track_id", None)
        if clip.get("link"):
            clip["link"] = renamed("link", clip["link"])
        if clip.get("group"):
            clip["group"] = renamed("group", clip["group"])
        if clip.get("ramp"):
            clip["ramp"] = {**clip["ramp"], "id": renamed("ramp", clip["ramp"]["id"])}
        origin = next((t for t in ctx.tracks if t["id"] == item.get("track_id")), None)
        if clip.get("scene") is not None:
            kinds: tuple[str, ...] = ("graphics",)
            media_kind = None
        elif clip.get("sequence"):  # clip compuesto: otra instancia de la misma secuencia
            kinds, media_kind = ("video",), None
        else:
            media_kind = ctx.get_media(clip.get("media_id"))["kind"]
            # El audio separado de un vídeo vuelve a una pista de sonido aunque su medio sea un vídeo.
            on_sound = origin is not None and origin["kind"] in AUDIO_TRACK_KINDS
            kinds = AUDIO_TRACK_KINDS if on_sound else _primary_kinds(media_kind)
        if origin is not None and origin["kind"] in kinds and not origin.get("locked"):
            track = origin
        else:
            track = next((t for t in ctx.tracks if t["kind"] in kinds and not t.get("locked")), None)
            if track is None:
                track = _new_track(ctx, kinds[0])
                _insert_track(ctx, track, None)
        if media_kind is not None and media_kind not in TRACK_ACCEPTS.get(track["kind"], set()):
            raise fail("incompatible", f"Una pista de {track['kind']} no admite medios de tipo {media_kind}.")
        placed.append((track, clip))
    if mode == "insert":
        span = max(clip_end(c) for _, c in placed) - time
        done: set[str] = set()
        for track, _ in placed:
            if track["id"] not in done:
                done.add(track["id"])
                _open_gap(ctx, track, time, span, bool(a.get("all_tracks")))
    for track, clip in placed:
        if mode == "overwrite":
            _clear_range(ctx, track, clip["timeline_start"], clip_end(clip))
        elif not _is_free(track, clip["timeline_start"], clip_end(clip)):
            raise fail("overlap", "Ya hay clips donde se pegaría. Usa «pegar insertando» o «pegar sobrescribiendo».")
        track["clips"].append(clip)
        _sorted(track)
    ctx.info["clip_ids"] = [c["id"] for _, c in placed]
    return "Pegar clip" if len(placed) == 1 else f"Pegar {len(placed)} clips"


ATTR_GROUPS: dict[str, tuple[str, ...]] = {
    "transform": (
        "scale", "x", "y", "rotation", "flip_h", "flip_v", "crop_left", "crop_top", "crop_right", "crop_bottom",
        "anchor_x", "anchor_y", "zoom", "focus_x", "focus_y",
    ),
    "opacity": ("opacity", "blend_mode"),
    "fades": ("fade_in", "fade_out"),
    "color": ("color",),
    "effects": ("effects",),
    "mask": ("mask",),
    # `mute_audio` no se pega: en un vídeo con el audio separado es lo que evita oírlo dos veces.
    "audio": (
        "volume_db", "highpass_hz", "lowpass_hz", "hum_hz", "hum_harmonics", "denoise_db",
        "denoise_floor_db", "eq_low_db", "eq_mid_db", "eq_high_db", "eq_bands", "comp_ratio", "comp_threshold_db",
        "comp_attack_ms", "comp_release_ms", "comp_makeup_db", "pan", "voice_fx",
    ),
}  # fmt: skip
VISUAL_GROUPS = ("transform", "opacity", "color", "effects", "mask")
ATTR_NAMES = {
    "transform": "transformación", "opacity": "opacidad", "fades": "fundidos", "color": "color", "effects": "efectos",
    "mask": "máscara", "audio": "audio",
}  # fmt: skip


def clip_paste_attributes(ctx: _Ctx, a: dict) -> str:
    """Pega en los clips elegidos los atributos de otro (`source_clip_id` o `source` = {params, automation}): por cada
    grupo pedido, los clips quedan con los mismos valores y keyframes (los que caen fuera de su duración se descartan)."""
    ids = a.get("clip_ids") or []
    groups = a.get("groups") or list(ATTR_GROUPS)
    if not ids:
        raise fail("bad_argument", "Elige los clips en los que pegar.")
    if not isinstance(groups, list) or not groups or any(g not in ATTR_GROUPS for g in groups):
        raise fail("bad_argument", f"Grupos de atributos válidos: {', '.join(ATTR_GROUPS)}.")
    if a.get("source_clip_id"):
        _, src = ctx.clip(a["source_clip_id"])
        src_params, src_auto = src.get("params") or {}, src.get("automation") or {}
    elif isinstance(a.get("source"), dict):
        src_params = a["source"].get("params") or {}
        src_auto = a["source"].get("automation") or {}
    else:
        raise fail("bad_argument", "Indica de qué clip se copian los atributos.")
    for cid in ids:
        track, clip = ctx.unlocked_clip(cid)
        on_sound = track["kind"] in AUDIO_TRACK_KINDS
        params = dict(clip.get("params") or {})
        auto = dict(clip.get("automation") or {})
        for group in groups:
            if on_sound and group in VISUAL_GROUPS:
                continue
            for key in ATTR_GROUPS[group]:
                if key in src_params:
                    params[key] = copy.deepcopy(src_params[key])
                else:
                    params.pop(key, None)
                points = [p for p in src_auto.get(key) or [] if p["t"] <= clip["duration"]]
                if points:
                    auto[key] = copy.deepcopy(points)
                else:
                    auto.pop(key, None)
        clip["params"] = params
        if auto:
            automation.validate(auto, clip["duration"])
            clip["automation"] = auto
        else:
            clip.pop("automation", None)
    names = ", ".join(ATTR_NAMES[g] for g in groups)
    return f"Pegar atributos ({names})"


# ---- Estabilizar, dividir en escenas e invertir (Fase 10) -----------------------------------------------------------


def _video_clip(ctx: _Ctx, clip_id: str, what: str) -> tuple[dict, dict, dict]:
    track, clip = ctx.unlocked_clip(clip_id)
    media = ctx.media.get(clip.get("media_id"))
    if track["kind"] != "video" or media is None or media["kind"] != "video":
        raise fail("bad_argument", f"Solo se puede {what} un clip de vídeo.")
    if speed_of(clip) == 0:
        raise fail("bad_argument", f"Un fotograma congelado no se puede {what}.")
    return track, clip, media


STABILIZE_DEFAULT_SMOOTHING = 15


def clip_stabilize(ctx: _Ctx, a: dict) -> str:
    """Aplica (o quita, con `remove`) la estabilización analizada para el tramo [from, to) del medio del clip
    (`file` = análisis de vidstabdetect). Con solo `smoothing` cambia la intensidad de una ya aplicada."""
    _, clip, _ = _video_clip(ctx, a["clip_id"], "estabilizar")
    params = dict(clip.get("params") or {})
    if a.get("remove"):
        if "stabilize" not in params:
            raise fail("no_change", "Este clip no está estabilizado.")
        del params["stabilize"]
        clip["params"] = params
        return "Quitar la estabilización"
    current = dict(params.get("stabilize") or {})
    if a.get("file"):
        current = {"file": a["file"], "from": _int(a, "from", 0), "to": _int(a, "to", 0)}
    elif not current:
        raise fail("bad_argument", "Falta el análisis de la estabilización: analiza el clip primero.")
    current["smoothing"] = a.get("smoothing", current.get("smoothing", STABILIZE_DEFAULT_SMOOTHING))
    params["stabilize"] = current
    clip["params"] = params
    return "Estabilizar"


# ---- Multicámara (sin anidar) ---------------------------------------------------------------------------------------
# Un clip multicámara es un clip normal con `params.multicam = {angles: [{media_id, shift}], angle}`: cada cámara y su
# desfase (`shift` = timeline_start − source_in de esa cámara: en el instante T del montaje se ve el segundo T − shift de
# su archivo). Dividir conserva timeline_start − source_in, así que cada trozo puede pasar a otra cámara.
MULTICAM_MAX = 9


def clip_multicam(ctx: _Ctx, a: dict) -> str:
    """Convierte un clip de vídeo en multicámara: él es la cámara 1 y `angles` las demás, con su desfase ya calculado."""
    track, clip = ctx.unlocked_clip(a["clip_id"])
    media = ctx.media.get(clip.get("media_id"))
    if track["kind"] != "video" or media is None or media["kind"] != "video":
        raise fail("bad_argument", "La multicámara se crea sobre un clip de vídeo.")
    if speed_of(clip) != 1 or clip.get("ramp"):
        raise fail("bad_speed", "La multicámara necesita el clip a velocidad normal.")
    others = a.get("angles")
    if not isinstance(others, list) or not 1 <= len(others) < MULTICAM_MAX:
        raise fail("bad_argument", f"Elige de 1 a {MULTICAM_MAX - 1} cámaras más.")
    angles = [{"media_id": clip["media_id"], "shift": clip["timeline_start"] - clip["source_in"]}]
    for item in others:
        m = ctx.media.get(item.get("media_id")) if isinstance(item, dict) else None
        if m is None or m["kind"] != "video" or isinstance(item.get("shift"), bool) or not isinstance(item.get("shift"), int):
            raise fail("bad_argument", "Cada cámara es {media_id de un vídeo, shift}.")
        if any(x["media_id"] == m["id"] for x in angles):
            raise fail("bad_argument", "Esa cámara ya está en la multicámara.")
        angles.append({"media_id": m["id"], "shift": item["shift"]})
    clip.setdefault("params", {})["multicam"] = {"angles": angles, "angle": 0}
    return f"Crear multicámara ({len(angles)} cámaras)"


def clip_switch_angle(ctx: _Ctx, a: dict) -> str:
    """Cambia de cámara un clip multicámara: desde `time` (cortando ahí, sin tocar su audio vinculado) o entero. Si esa
    cámara deja de grabar antes del final del trozo, se corta también ahí y lo que sigue mantiene la cámara anterior."""
    track, clip = ctx.unlocked_clip(a["clip_id"])
    mc = (clip.get("params") or {}).get("multicam")
    if not mc:
        raise fail("not_multicam", "Ese clip no es multicámara.")
    angle = a.get("angle")
    if isinstance(angle, bool) or not isinstance(angle, int) or not 0 <= angle < len(mc["angles"]):
        raise fail("bad_argument", f"Elige una cámara entre 1 y {len(mc['angles'])}.")
    if speed_of(clip) != 1:
        raise fail("bad_speed", "Cambiar de cámara necesita el clip a velocidad normal.")
    grid = ctx.grid
    target = clip
    if a.get("time") is not None:
        t = grid.snap(_int(a, "time", 0))
        if clip["timeline_start"] + grid.frame <= t <= clip_end(clip) - grid.frame:
            new_id = _split_one(ctx, track, clip, t)
            target = next(c for c in track["clips"] if c["id"] == new_id)
    if target["params"]["multicam"]["angle"] == angle:
        raise fail("no_change", f"Ese tramo ya muestra la cámara {angle + 1}.")
    cam = mc["angles"][angle]
    media = ctx.media.get(cam["media_id"])
    source_in = target["timeline_start"] - cam["shift"]
    if media is None or source_in < 0 or source_in >= media.get("duration", 0):
        raise fail("angle_gap", f"La cámara {angle + 1} no grabó este momento.")
    covered = grid.floor(target["timeline_start"] + media["duration"] - source_in)  # hasta donde grabó esa cámara
    if covered < clip_end(target):
        if covered < target["timeline_start"] + grid.frame:
            raise fail("angle_gap", f"La cámara {angle + 1} no grabó este momento.")
        _split_one(ctx, track, target, covered)  # lo que sigue se queda en la cámara que estaba
    target["media_id"] = cam["media_id"]
    target["source_in"] = source_in
    target["params"]["multicam"] = {**target["params"]["multicam"], "angle": angle}
    ctx.info["clip_id"] = target["id"]
    return f"Cambiar a la cámara {angle + 1}"


def clip_split_at(ctx: _Ctx, a: dict) -> str:
    """Divide un clip (y sus vinculados) en varios instantes de la línea de tiempo, p. ej. en las escenas detectadas."""
    track, clip = ctx.unlocked_clip(a["clip_id"])
    times = a.get("times")
    if not isinstance(times, list) or not times or any(isinstance(t, bool) or not isinstance(t, int) for t in times):
        raise fail("bad_argument", "Indica los instantes en los que dividir.")
    grid = ctx.grid
    start, end = clip["timeline_start"], clip_end(clip)
    cuts = sorted({grid.snap(t) for t in times if start + grid.frame <= grid.snap(t) <= end - grid.frame}, reverse=True)
    if not cuts:
        raise fail("nothing_to_split", "Ninguno de esos instantes cae dentro del clip.")
    created: list[str] = []
    for t in cuts:  # de atrás hacia delante: el clip original sigue siendo la parte que contiene los cortes que faltan
        before = {c["id"] for tr in ctx.tracks for c in tr["clips"]}
        clip_split(ctx, {"time": t, "clip_ids": [clip["id"]], "ignore_link": a.get("ignore_link", False)})
        created += [c["id"] for tr in ctx.tracks for c in tr["clips"] if c["id"] not in before]
    ctx.info["clip_ids"] = created
    return f"Dividir en {len(cuts) + 1} partes"


REVERSED_KEYS = {"id", "path", "kind", "fingerprint", "duration", "probe", "origin", "reversed_from", "reversed_range"}


def clip_reverse(ctx: _Ctx, a: dict) -> str:
    """Reproducción inversa. Un clip normal pasa a usar el vídeo invertido `derived` (generado con
    media/tools.reverse_media para un tramo [from, to) de su medio); un clip ya invertido vuelve al original. El instante r
    del invertido es to − r del original: el clip muestra el mismo material, al revés."""
    _, clip, media = _video_clip(ctx, a["clip_id"], "invertir")
    _refuse_linked(clip, "invertirlo")
    if clip.get("ramp"):
        raise fail("ramp_member", "Este clip es un escalón de una rampa de velocidad: quita la rampa primero.")
    params = clip.get("params") or {}
    if params.get("stabilize") or params.get("audio_from"):
        raise fail(
            "bad_argument", "Quita la estabilización y la reducción de ruido por modelo antes de invertir el clip."
        )
    s0 = clip["source_in"]
    s1 = s0 + source_span(clip)
    if media.get("reversed_from"):  # volver al original
        rng = media["reversed_range"]
        clip["media_id"] = media["reversed_from"]
        clip["source_in"] = rng["to"] - s1
        return "Quitar la reproducción inversa"
    entry = a.get("derived")
    if (
        not isinstance(entry, dict)
        or not REVERSED_KEYS.issuperset(entry)
        or entry.get("kind") != "video"
        or entry.get("reversed_from") != media["id"]
        or not all(isinstance(entry.get(k), str) and entry[k] for k in ("id", "path", "fingerprint"))
        or not isinstance(entry.get("reversed_range"), dict)
    ):
        raise fail("bad_argument", "El vídeo invertido no tiene el formato esperado.")
    rng = entry["reversed_range"]
    if not (rng["from"] <= s0 and s1 <= rng["to"]):
        raise fail("reverse_range", "El vídeo invertido no cubre todo el clip: vuelve a generarlo.")
    if entry["id"] not in ctx.media:
        ctx.new_media.append(entry)
        ctx.media[entry["id"]] = entry
    clip["media_id"] = entry["id"]
    clip["source_in"] = rng["to"] - s1
    return "Reproducción inversa"


# ---- Marcadores de la línea de tiempo (Fase 10) ---------------------------------------------------------------------

MARKER_COLORS = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "gray")


def _marker_fields(a: dict, marker: dict) -> None:
    if "name" in a:
        name = a["name"]
        if not isinstance(name, str) or len(name) > 200:
            raise fail("bad_argument", "El nombre del marcador debe ser un texto de hasta 200 caracteres.")
        if name.strip():
            marker["name"] = name.strip()
        else:
            marker.pop("name", None)
    if "comment" in a:
        comment = a["comment"]
        if not isinstance(comment, str) or len(comment) > 2000:
            raise fail("bad_argument", "El comentario del marcador debe ser un texto de hasta 2000 caracteres.")
        if comment.strip():
            marker["comment"] = comment.strip()
        else:
            marker.pop("comment", None)
    if "color" in a:
        if a["color"] not in MARKER_COLORS:
            raise fail("bad_argument", f"Colores de marcador: {', '.join(MARKER_COLORS)}.")
        marker["color"] = a["color"]


def _marker(ctx: _Ctx, marker_id: str) -> dict:
    for m in ctx.markers:
        if m["id"] == marker_id:
            return m
    raise fail("unknown_marker", "Ese marcador no existe.")


def marker_add(ctx: _Ctx, a: dict) -> str:
    marker = {"id": ctx.ids(), "time": ctx.grid.snap(_int(a, "time", 0)), "color": "orange"}
    _marker_fields(a, marker)
    ctx.markers.append(marker)
    ctx.markers.sort(key=lambda m: (m["time"], m["id"]))
    ctx.info["marker_id"] = marker["id"]
    return f"Marcador «{marker['name']}»" if marker.get("name") else "Añadir marcador"


def marker_update(ctx: _Ctx, a: dict) -> str:
    marker = _marker(ctx, a.get("marker_id", ""))
    if "time" in a:
        marker["time"] = ctx.grid.snap(_int(a, "time", 0))
    _marker_fields(a, marker)
    ctx.markers.sort(key=lambda m: (m["time"], m["id"]))
    return "Editar marcador"


def marker_delete(ctx: _Ctx, a: dict) -> str:
    if a.get("all"):
        if not ctx.markers:
            raise fail("no_change", "No hay marcadores.")
        ctx.markers.clear()
        return "Quitar todos los marcadores"
    ctx.markers.remove(_marker(ctx, a.get("marker_id", "")))
    return "Quitar marcador"


AUTOMATION_NAMES = {
    "volume_db": "volumen",
    "opacity": "opacidad",
    "x": "posición X",
    "y": "posición Y",
    "zoom": "zoom",
    "focus_x": "foco X",
    "focus_y": "foco Y",
    "rotation": "rotación",
}


def _automation_target(ctx: _Ctx, a: dict) -> tuple[dict, str]:
    _, clip = ctx.unlocked_clip(a["clip_id"])
    param = a.get("param")
    if param not in automation.PARAMS:
        raise fail("bad_automation", f"«{param}» no se puede automatizar con keyframes.")
    anims = clip.get("animations") or {}
    owner = next((s for s in animations.SLOTS if s in anims and param in anims[s]["tracks"]), None)
    if owner:
        raise fail(
            "animated_param",
            f"La {AUTOMATION_NAMES[param]} la controla la animación de {animations.SLOT_NAMES[owner]} "
            f"«{anims[owner]['name']}». Quítala para editar sus keyframes.",
        )
    return clip, param


def _store_automation(clip: dict, param: str, points: list[dict]) -> None:
    auto = dict(clip.get("automation") or {})
    if points:
        auto[param] = points
    else:
        auto.pop(param, None)
    automation.validate(auto, clip["duration"])
    if auto:
        clip["automation"] = auto
    else:
        clip.pop("automation", None)


def clip_automation_set(ctx: _Ctx, a: dict) -> str:
    """Sustituye todos los keyframes de un parámetro (lista vacía = quitarlos)."""
    clip, param = _automation_target(ctx, a)
    raw = a.get("points")
    if not isinstance(raw, list) or any(not isinstance(p, dict) or "t" not in p or "v" not in p for p in raw):
        raise fail("bad_automation", "Los keyframes deben ser una lista de {t, v}.")
    _store_automation(clip, param, automation.normalize(raw))
    return f"Keyframes de {AUTOMATION_NAMES[param]}" if raw else f"Quitar keyframes de {AUTOMATION_NAMES[param]}"


def clip_automation_point(ctx: _Ctx, a: dict) -> str:
    """Añade un keyframe (o cambia el que ya está en ese instante). `t` son flicks desde el inicio del clip."""
    clip, param = _automation_target(ctx, a)
    t = _int(a, "t", 0)
    v = a.get("v")
    if isinstance(v, bool) or not isinstance(v, int | float):
        raise fail("bad_automation", "El valor del keyframe debe ser un número.")
    points = [p for p in (clip.get("automation") or {}).get(param, []) if p["t"] != t]
    points.append({"t": t, "v": v, "ease": a.get("ease", "linear"), **({"curve": a["curve"]} if "curve" in a else {})})
    _store_automation(clip, param, automation.normalize(points))
    return f"Keyframe de {AUTOMATION_NAMES[param]}"


def clip_automation_remove(ctx: _Ctx, a: dict) -> str:
    clip, param = _automation_target(ctx, a)
    t = _int(a, "t", 0)
    points = (clip.get("automation") or {}).get(param, [])
    kept = [p for p in points if p["t"] != t]
    if len(kept) == len(points):
        raise fail("bad_automation", "No hay ningún keyframe en ese instante.")
    _store_automation(clip, param, kept)
    return f"Quitar keyframe de {AUTOMATION_NAMES[param]}"


def clip_animate(ctx: _Ctx, a: dict) -> str:
    """Pone o quita una animación de entrada, salida o bucle (ADR-0018) en uno o varios clips de imagen.
    `preset` es el preset completo (el servicio lo busca por su id) o None para quitarla; `duration`, en flicks
    (opcional: la del preset)."""
    slot = a.get("slot")
    if slot not in animations.SLOTS:
        raise fail("bad_argument", "La animación debe ser de entrada («in»), salida («out») o bucle («loop»).")
    clip_ids = a.get("clip_ids")
    if not isinstance(clip_ids, list) or not clip_ids:
        raise fail("bad_argument", "Indica los clips que se animan.")
    preset = a.get("preset")
    try:
        value = None if preset is None else animations.make_slot(preset, a.get("duration"))
    except animations.AnimationError as exc:
        raise fail("bad_animation", exc.user_message) from exc
    if value is not None and preset["kind"] != slot:
        raise fail("bad_animation", f"«{preset['name']}» no es una animación de {animations.SLOT_NAMES[slot]}.")
    for cid in clip_ids:
        track, clip = ctx.unlocked_clip(cid)
        if track["kind"] in AUDIO_TRACK_KINDS:
            raise fail("bad_animation", "Un clip de audio no tiene imagen que animar.")
        if track["kind"] == "graphics":
            raise fail("bad_animation", "Las animaciones de títulos y gráficos todavía no están disponibles.")
        if value is None and slot not in (clip.get("animations") or {}):
            continue
        try:
            animations.set_slot(clip, slot, value)
        except animations.AnimationError as exc:
            raise fail("bad_animation", exc.user_message) from exc
    name = animations.SLOT_NAMES[slot]
    return f"Animación de {name} «{value['name']}»" if value else f"Quitar la animación de {name}"


def _refresh_animations(ctx: _Ctx) -> None:
    """Las animaciones van pegadas al principio y al final del clip: tras cualquier operación, sus keyframes se
    regeneran con la duración actual (recortar, dividir, cambiar la velocidad…)."""
    for track in ctx.tracks:
        for clip in track["clips"]:
            if clip.get("animations"):
                try:
                    animations.refresh(clip)
                except animations.AnimationError as exc:
                    raise fail("bad_animation", exc.user_message, clip["id"]) from exc


def _speed_arg(a: dict) -> Fraction:
    s = a.get("speed")
    if isinstance(s, dict) and isinstance(s.get("num"), int) and isinstance(s.get("den"), int) and s["den"] > 0:
        value = Fraction(s["num"], s["den"])
    elif isinstance(s, int | float) and not isinstance(s, bool):
        value = Fraction(str(s)).limit_denominator(1000)
    else:
        raise fail("bad_argument", "Indica la velocidad como número (p. ej. 2 = doble) o como {num, den}.")
    if not MIN_SPEED <= value <= MAX_SPEED:
        raise fail("bad_speed", f"La velocidad debe estar entre {float(MIN_SPEED):g}× y {float(MAX_SPEED):g}×.")
    return value


def clip_speed(ctx: _Ctx, a: dict) -> str:
    """Cambia la velocidad constante de un clip conservando el tono del audio. El tramo de origen que usa no cambia:
    el clip pasa a durar `origen / velocidad`. Con `ripple`, los clips siguientes de la pista se desplazan."""
    track, clip = ctx.unlocked_clip(a["clip_id"])
    media = ctx.media.get(clip.get("media_id"))
    if not clip.get("sequence") and (media is None or media["kind"] == "image"):
        raise fail("bad_argument", "Las imágenes y los gráficos no tienen velocidad.")
    old = speed_of(clip)
    if old == 0:
        raise fail("bad_argument", "Este clip es un fotograma congelado: no tiene velocidad.")
    if clip.get("ramp"):
        raise fail("ramp_member", "Este clip es un escalón de una rampa de velocidad: cambia o quita la rampa.")
    _refuse_linked(clip, "cambiar su velocidad")
    new = _speed_arg(a)
    if new == old:
        raise fail("no_change", "El clip ya tiene esa velocidad.")
    grid = ctx.grid
    span = source_span(clip)
    new_duration = grid.floor(int(Fraction(span) / new))
    if new_duration < grid.frame:
        raise fail("bad_duration", "Con esa velocidad el clip duraría menos de un fotograma.")
    delta = new_duration - clip["duration"]
    later = [c for c in track["clips"] if c is not clip and c["timeline_start"] >= clip_end(clip)]
    if a.get("ripple"):
        _shift_clips(ctx, {c["id"]: delta for c in later})
    elif delta > 0 and any(c["timeline_start"] < clip["timeline_start"] + new_duration for c in later):
        raise fail(
            "overlap",
            "Con esa velocidad el clip chocaría con el siguiente. Usa «cerrar/abrir hueco» o recórtalo primero.",
        )
    if clip.get("automation"):  # los keyframes siguen al contenido: su escala de tiempo cambia con la velocidad
        ratio = Fraction(new_duration, clip["duration"])
        for pts in clip["automation"].values():
            last = -1
            for p in pts:
                p["t"] = min(new_duration, max(last + 1, round(p["t"] * ratio)))
                last = p["t"]
    clip["speed"] = {"num": new.numerator, "den": new.denominator}
    clip["duration"] = new_duration
    ctx.info["duration"] = new_duration
    return f"Velocidad {float(new):g}×"


# ---- Efectos por tramo (etapa 12 del plan A–H) ------------------------------------------------------
#
# Color, volumen o velocidad durante un tramo [start, end) de un clip, sin tocar el resto: se corta el clip (y sus
# vinculados) en los bordes del tramo y el efecto va a la pieza de dentro. Todo es UNA operación (un paso de deshacer).
# Cada pieza afectada guarda una marca `range_effects: [{id, kind, prev}]` con el valor anterior, para listar el efecto
# como una unidad y quitarlo restaurando ese valor. Al quitarlo, los cortes se quedan (se documenta).

RANGE_EFFECT_KINDS = ("color", "volume", "speed")
RANGE_EFFECT_LABELS = {"color": "color", "volume": "volumen", "speed": "velocidad"}


def _range_pieces(ctx: _Ctx, clip_id: str, start: int, end: int) -> tuple[dict, dict, list[tuple[dict, dict]]]:
    """Corta el clip (y sus vinculados) en `start` y `end` y devuelve (pista, pieza de dentro, piezas vinculadas)."""
    grid = ctx.grid
    track, clip = ctx.unlocked_clip(clip_id)
    s = grid.snap(max(start, clip["timeline_start"]))
    e = grid.snap(min(end, clip_end(clip)))
    if e - s < grid.frame:
        raise fail("bad_range", "El tramo tiene que durar al menos un fotograma y caer dentro del clip.")
    if clip.get("ramp"):
        raise fail("ramp_member", "Este clip es un escalón de una rampa de velocidad: cambia o quita la rampa.")
    if e <= clip_end(clip) - grid.frame:
        clip_split(ctx, {"time": e, "clip_ids": [clip["id"]]})  # `clip` queda como la parte de la izquierda
    inner = clip
    if s >= clip["timeline_start"] + grid.frame:
        ctx.info.pop("clip_ids", None)
        clip_split(ctx, {"time": s, "clip_ids": [clip["id"]]})
        created = set(ctx.info.pop("clip_ids", []))
        inner = next(c for c in track["clips"] if c["id"] in created)  # la parte de la derecha, en la misma pista
    partners = [(t, c) for t, c in _partners(ctx, inner) if c["timeline_start"] == s and clip_end(c) == e]
    return track, inner, partners


def _has_audio(ctx: _Ctx, track: dict, clip: dict) -> bool:
    media = ctx.media.get(clip.get("media_id"))
    return bool(media and media["kind"] != "image" and (media.get("probe") or {}).get("audio")) and track["kind"] != "graphics"  # fmt: skip


def clip_range_effect(ctx: _Ctx, a: dict) -> str:
    """Efecto durante un tramo: `{clip_id, start, end, kind: color|volume|speed, value}`.
    - color: ajustes de color que se SUMAN al color de la pieza (`{exposure, contrast, saturation, temperature…}`).
    - volume: volumen en dB de la pieza y de su audio vinculado (de −60 a 24).
    - speed: velocidad constante (0,25–4) de la pieza; los clips siguientes de la pista se desplazan."""
    kind = a.get("kind")
    if kind not in RANGE_EFFECT_KINDS:
        raise fail("bad_argument", "El efecto por tramo debe ser de color, volumen o velocidad.")
    start, end = _int(a, "start", 0), _int(a, "end", 0)
    value = a.get("value")
    effect_id = a.get("effect_id") or ctx.ids()
    if kind == "volume" and (isinstance(value, bool) or not isinstance(value, (int, float)) or not -60 <= value <= 24):
        raise fail("bad_argument", "El volumen del tramo debe estar entre −60 y 24 dB.")
    if kind == "color" and (not isinstance(value, dict) or not value):
        raise fail("bad_argument", "Indica el ajuste de color del tramo.")
    track, inner, partners = _range_pieces(ctx, a["clip_id"], start, end)
    pieces = [(track, inner), *partners]
    for _t, c in pieces:
        if any(m["kind"] == kind for m in c.get("range_effects") or []):
            raise fail("overlap_effect", f"Ese tramo ya tiene un efecto de {RANGE_EFFECT_LABELS[kind]}: edítalo o quítalo antes.")  # fmt: skip
    if kind == "color":
        if track["kind"] != "video":
            raise fail("incompatible", "El color por tramo es para clips de vídeo o imagen.")
        prev = (inner.get("params") or {}).get("color")
        merged = dict(prev or {})
        for key, delta in value.items():
            if isinstance(delta, bool) or not isinstance(delta, (int, float)):
                raise fail("bad_argument", f"El ajuste de color «{key}» debe ser un número.")
            merged[key] = round(merged.get(key, 0) + delta, 3)
        validate_params({"color": merged})
        inner.setdefault("params", {})["color"] = merged
        inner.setdefault("range_effects", []).append({"id": effect_id, "kind": kind, "prev": prev})
    elif kind == "volume":
        targets = [(t, c) for t, c in pieces if _has_audio(ctx, t, c)]
        if not targets:
            raise fail("no_audio", "Ese tramo no tiene audio.")
        for _t, c in targets:
            prev = (c.get("params") or {}).get("volume_db")
            c.setdefault("params", {})["volume_db"] = float(value)
            c.setdefault("range_effects", []).append({"id": effect_id, "kind": kind, "prev": prev})
    else:
        prev = dict(inner.get("speed") or {"num": 1, "den": 1})
        clip_speed(ctx, {"clip_id": inner["id"], "speed": value, "ripple": True})
        inner.setdefault("range_effects", []).append({"id": effect_id, "kind": kind, "prev": prev})
    ctx.info.update(effect_id=effect_id, clip_id=inner["id"])
    return f"{RANGE_EFFECT_LABELS[kind].capitalize()} en un tramo"


def clip_range_effect_remove(ctx: _Ctx, a: dict) -> str:
    """Quita un efecto por tramo (`{effect_id}`) restaurando el valor que había antes. Los cortes se quedan."""
    effect_id = a.get("effect_id")
    found = [(t, c, m) for t in ctx.tracks for c in t["clips"] for m in c.get("range_effects") or [] if m["id"] == effect_id]  # fmt: skip
    if not found:
        raise fail("unknown_effect", "Ese efecto por tramo ya no existe.")
    kind = found[0][2]["kind"]
    for track, clip, mark in found:
        ctx.assert_unlocked(track)
        if kind == "speed":
            prev = Fraction(mark["prev"]["num"], mark["prev"]["den"])
            if speed_of(clip) != prev:
                clip_speed(ctx, {"clip_id": clip["id"], "speed": {"num": prev.numerator, "den": prev.denominator}, "ripple": True})  # fmt: skip
        else:
            key = "color" if kind == "color" else "volume_db"
            params = clip.setdefault("params", {})
            if mark["prev"] is None:
                params.pop(key, None)
            else:
                params[key] = mark["prev"]
        clip["range_effects"] = [m for m in clip["range_effects"] if m["id"] != effect_id]
        if not clip["range_effects"]:
            del clip["range_effects"]
    return f"Quitar {RANGE_EFFECT_LABELS[kind]} del tramo"


def range_effects_listing(doc: dict) -> list[dict]:
    """Efectos por tramo del montaje principal: uno por id, con su tramo y sus clips."""
    out: dict[str, dict] = {}
    for track in doc["timeline"]["tracks"]:
        for clip in track["clips"]:
            for m in clip.get("range_effects") or []:
                item = out.setdefault(m["id"], {"id": m["id"], "kind": m["kind"], "start": clip["timeline_start"],
                                                "end": clip_end(clip), "clip_ids": []})  # fmt: skip
                item["start"] = min(item["start"], clip["timeline_start"])
                item["end"] = max(item["end"], clip_end(clip))
                item["clip_ids"].append(clip["id"])
                if m["kind"] == "color":
                    item["value"] = (clip.get("params") or {}).get("color")
                elif m["kind"] == "volume":
                    item["value"] = (clip.get("params") or {}).get("volume_db")
                else:
                    item["value"] = float(speed_of(clip))
    return sorted(out.values(), key=lambda e: (e["start"], e["kind"]))


# ---- Rampas de velocidad (Fase 9) -------------------------------------------------------------------


def _ramp_pieces(track: dict, ramp_id: str) -> list[dict]:
    return sorted(
        (c for c in track["clips"] if (c.get("ramp") or {}).get("id") == ramp_id), key=lambda c: c["timeline_start"]
    )


def _check_ramp_intact(pieces: list[dict]) -> None:
    for prev, nxt in zip(pieces, pieces[1:], strict=False):
        if nxt["timeline_start"] != clip_end(prev) or nxt["source_in"] != prev["source_in"] + source_span(prev):
            raise fail(
                "ramp_broken",
                "Los tramos de esta rampa ya no son contiguos (se movieron o recortaron). Rehaz la rampa desde el clip entero.",
            )


def _remap_automation(clip: dict, to_new: Callable[[int], int]) -> dict:
    """Keyframes de un clip con los tiempos pasados por `to_new` (siempre crecientes)."""
    out: dict = {}
    for param, pts in (clip.get("automation") or {}).items():
        mapped, last = [], -1
        for p in pts:
            t = max(last + 1, to_new(p["t"]))
            mapped.append({**p, "t": t})
            last = t
        out[param] = mapped
    return out


def _merge_ramp(ctx: _Ctx, track: dict, pieces: list[dict], speed: Fraction) -> tuple[dict, int]:
    """Une los escalones de una rampa en UN clip de velocidad constante. Devuelve (clip, duración que ocupaban)."""
    _check_ramp_intact(pieces)
    first = pieces[0]
    old_total = sum(p["duration"] for p in pieces)
    src_total = sum(source_span(p) for p in pieces)
    grid = ctx.grid
    duration = grid.floor(int(Fraction(src_total) / speed))
    if duration < grid.frame:
        raise fail("bad_duration", "Con esa velocidad el clip duraría menos de un fotograma.")
    # Keyframes: cada escalón → tiempo global de la rampa → posición del material → tiempo del clip unido.
    merged_auto: dict[str, list[dict]] = {}
    offset = 0
    src_offset = 0
    for p in pieces:
        ps = speed_of(p)
        for param, pts in _remap_automation(
            p, lambda t, ps=ps, so=src_offset: int(Fraction(so + int(t * ps)) / speed)
        ).items():
            merged_auto.setdefault(param, []).extend(pts)
        offset += p["duration"]
        src_offset += source_span(p)
    merged = copy.deepcopy(first)
    merged.pop("ramp", None)
    merged["duration"] = duration
    merged["speed"] = {"num": speed.numerator, "den": speed.denominator}
    last_params = pieces[-1].get("params") or {}
    if "fade_out" in last_params:
        merged.setdefault("params", {})["fade_out"] = last_params["fade_out"]
    if merged_auto:
        merged["automation"] = {k: [{**p, "t": min(duration, p["t"])} for p in v] for k, v in merged_auto.items()}
    else:
        merged.pop("automation", None)
    track["clips"] = [c for c in track["clips"] if c not in pieces]
    track["clips"].append(merged)
    _sorted(track)
    return merged, old_total


def _shift_later(
    ctx: _Ctx, track: dict, group: list[dict], delta: int, ripple: bool, end: int, new_end: int
) -> None:
    ids = {c["id"] for c in group}
    later = [c for c in track["clips"] if c["id"] not in ids and c["timeline_start"] >= end]
    if ripple:
        _shift_clips(ctx, {c["id"]: delta for c in later})
    elif delta > 0 and any(c["timeline_start"] < new_end for c in later):
        raise fail(
            "overlap",
            "Con esa velocidad el clip chocaría con el siguiente. Usa «cerrar/abrir hueco» o recórtalo primero.",
        )


def clip_speed_ramp(ctx: _Ctx, a: dict) -> str:
    """Rampa de velocidad: la velocidad cambia a lo largo del material del clip (ver speed_ramp). Se hace con una sucesión
    de clips contiguos de velocidad constante. Con `ripple`, los clips siguientes de la pista se desplazan."""
    track, clip = ctx.unlocked_clip(a["clip_id"])
    media = ctx.media.get(clip.get("media_id"))
    if media is None or media["kind"] == "image":
        raise fail("bad_argument", "Las imágenes no tienen velocidad.")
    if speed_of(clip) == 0:
        raise fail("bad_argument", "Este clip es un fotograma congelado: no tiene velocidad.")
    _refuse_linked(clip, "hacer una rampa de velocidad")
    points = speed_ramp.validate_points(a.get("points"))
    steps = a.get("steps", speed_ramp.DEFAULT_STEPS)
    ease = a.get("ease", "smooth")
    if (
        isinstance(steps, bool)
        or not isinstance(steps, int)
        or not speed_ramp.MIN_STEPS <= steps <= speed_ramp.MAX_STEPS
    ):
        raise fail(
            "bad_argument", f"Los escalones deben ser un entero entre {speed_ramp.MIN_STEPS} y {speed_ramp.MAX_STEPS}."
        )
    if ease not in speed_ramp.EASES:
        raise fail("bad_argument", "La suavización debe ser «linear» o «smooth».")
    grid = ctx.grid
    group = [clip]
    if clip.get("ramp"):  # rehacer una rampa: primero se unen sus escalones
        group = _ramp_pieces(track, clip["ramp"]["id"])
        base, old_total = _merge_ramp(ctx, track, group, Fraction(1))
    else:
        base, old_total = clip, clip["duration"]
    start, old_end = base["timeline_start"], base["timeline_start"] + old_total
    s0 = speed_of(base)
    span = source_span(base)
    plan = speed_ramp.plan_ramp(span, points, steps, ease, grid.frame, grid.floor)
    starts, t = [], 0
    for _src, duration, _sp in plan:
        starts.append(t)
        t += duration
    new_total = t

    def to_new(old_t: int) -> int:
        s = int(old_t * s0)
        k = max(i for i, (src, _d, _sp) in enumerate(plan) if src <= s) if s >= plan[0][0] else 0
        src, duration, sp = plan[k]
        return min(new_total, starts[k] + min(duration, int(Fraction(s - src) / sp)))

    mapped_auto = _remap_automation(base, to_new)
    rid = ctx.ids()
    pieces: list[dict] = []
    for k, (src, duration, sp) in enumerate(plan):
        piece = copy.deepcopy(base)
        piece["id"] = base["id"] if k == 0 else ctx.ids()
        piece["source_in"] = base["source_in"] + src
        piece["timeline_start"] = start + starts[k]
        piece["duration"] = duration
        piece["speed"] = {"num": sp.numerator, "den": sp.denominator}
        piece["ramp"] = {
            "id": rid, "index": k, "of": len(plan), "ease": ease,
            "points": [{"at": at, "speed": sp_} for at, sp_ in points],
        }  # fmt: skip
        params = piece.get("params")
        if params is not None:
            if k > 0:
                params.pop("fade_in", None)
            if k < len(plan) - 1:
                params.pop("fade_out", None)
        if k > 0:
            piece.pop("transition", None)
        sliced = {p: automation.slice_points(v, starts[k], starts[k] + duration) for p, v in mapped_auto.items()}
        sliced = {p: v for p, v in sliced.items() if v}
        if sliced:
            piece["automation"] = sliced
        else:
            piece.pop("automation", None)
        pieces.append(piece)
    _shift_later(ctx, track, [base], new_total - old_total, bool(a.get("ripple")), old_end, start + new_total)
    track["clips"] = [c for c in track["clips"] if c is not base]
    track["clips"].extend(pieces)
    _sorted(track)
    ctx.info.update({"ramp_id": rid, "clip_ids": [p["id"] for p in pieces], "duration": new_total, "steps": len(plan)})
    return f"Rampa de velocidad ({len(plan)} escalones)"


def clip_speed_ramp_clear(ctx: _Ctx, a: dict) -> str:
    """Quita la rampa: une sus escalones en un clip de velocidad constante (1× por defecto)."""
    track, clip = ctx.unlocked_clip(a["clip_id"])
    if not clip.get("ramp"):
        raise fail("no_change", "Este clip no tiene una rampa de velocidad.")
    speed = _speed_arg({"speed": a.get("speed", 1)})
    pieces = _ramp_pieces(track, clip["ramp"]["id"])
    start, old_end = pieces[0]["timeline_start"], clip_end(pieces[-1])
    merged, old_total = _merge_ramp(ctx, track, pieces, speed)
    _shift_later(
        ctx, track, [merged], merged["duration"] - old_total, bool(a.get("ripple")), old_end, start + merged["duration"]
    )
    ctx.info.update({"clip_id": merged["id"], "duration": merged["duration"]})
    return "Quitar rampa de velocidad"


# ---- Versiones alternativas (Fase 9) ----------------------------------------------------------------

MAX_VERSIONS = 20
VERSION_KINDS = ("manual", "short", "clean")


def _tracks_end(tracks: list[dict]) -> int:
    return max((clip_end(c) for t in tracks for c in t["clips"]), default=0)


def _find_version(ctx: _Ctx, version_id: str) -> dict:
    for v in ctx.versions:
        if v["id"] == version_id:
            return v
    raise fail("unknown_version", "Esa versión no existe.", version_id)


def _clean_name(raw: object, default: str) -> str:
    if raw is None:
        return default
    if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > 80:
        raise fail("bad_argument", "El nombre de la versión debe tener entre 1 y 80 caracteres.")
    return raw.strip()


def _append_version(ctx: _Ctx, name: str, kind: str, note: str | None, tracks: list[dict], meta: dict) -> dict:
    if len(ctx.versions) >= MAX_VERSIONS:
        raise fail("too_many_versions", f"Hay {MAX_VERSIONS} versiones: borra alguna antes de guardar otra.")
    version = {
        "id": ctx.ids(), "name": name, "kind": kind, "created_at": datetime.now(UTC).isoformat(),
        "note": note, "duration": _tracks_end(tracks), "tracks": copy.deepcopy(tracks), "meta": meta,
    }  # fmt: skip
    ctx.versions.append(version)
    ctx.info["version_id"] = version["id"]
    return version


def version_save(ctx: _Ctx, a: dict) -> str:
    """Guarda la línea de tiempo actual como una versión (instantánea)."""
    if not ctx.has_clips():
        raise fail("empty_timeline", "No hay nada que guardar: la línea de tiempo está vacía.")
    name = _clean_name(a.get("name"), f"Versión {len(ctx.versions) + 1}")
    version = _append_version(ctx, name, "manual", a.get("note"), ctx.tracks, {})
    if ctx.markers:
        version["markers"] = copy.deepcopy(ctx.markers)
    return f"Guardar versión «{name}»"


def version_add(ctx: _Ctx, a: dict) -> str:
    """Añade una versión generada (corta, limpia…) con su línea de tiempo ya calculada. Se comprueba como cualquier montaje."""
    data = a.get("version")
    if not isinstance(data, dict) or not isinstance(data.get("tracks"), list):
        raise fail("bad_argument", "La versión necesita su línea de tiempo («tracks»).")
    kind = data.get("kind", "manual")
    if kind not in VERSION_KINDS:
        raise fail("bad_argument", "El tipo de versión no es válido.")
    probe = dict(ctx.result_doc())
    probe["timeline"] = {**ctx.doc["timeline"], "tracks": data["tracks"]}
    validate_semantics(probe)  # un montaje imposible (medios que no existen, solapes…) se rechaza al guardarlo
    name = _clean_name(data.get("name"), f"Versión {len(ctx.versions) + 1}")
    _append_version(ctx, name, kind, data.get("note"), data["tracks"], data.get("meta") or {})
    return f"Nueva versión «{name}»"


def version_restore(ctx: _Ctx, a: dict) -> str:
    """Pone la línea de tiempo de una versión como la actual (se puede deshacer; la versión sigue guardada)."""
    version = _find_version(ctx, a["version_id"])
    for t in ctx.tracks:
        ctx.assert_unlocked(t)
    ctx.tracks = copy.deepcopy(version["tracks"])
    if "markers" in version:  # las versiones generadas no guardan marcadores: se conservan los actuales
        ctx.markers = copy.deepcopy(version["markers"])
    return f"Restaurar versión «{version['name']}»"


def version_rename(ctx: _Ctx, a: dict) -> str:
    version = _find_version(ctx, a["version_id"])
    name = _clean_name(a.get("name"), version["name"])
    if name == version["name"]:
        raise fail("no_change", "La versión ya se llama así.")
    version["name"] = name
    return f"Renombrar versión «{name}»"


def version_delete(ctx: _Ctx, a: dict) -> str:
    version = _find_version(ctx, a["version_id"])
    ctx.versions.remove(version)
    return f"Borrar versión «{version['name']}»"


FREEZE_DEFAULT_S = 2
FREEZE_KEEP = ("opacity", "scale", "x", "y")


def clip_freeze(ctx: _Ctx, a: dict) -> str:
    """Congela el fotograma que hay en `time`: lo inserta como un clip nuevo de `duration` y desplaza los clips
    siguientes de esa pista (el resto de pistas no se toca)."""
    track, clip = ctx.unlocked_clip(a["clip_id"])
    media = ctx.media.get(clip.get("media_id"))
    if media is None or media["kind"] != "video":
        raise fail("bad_argument", "Solo se puede congelar un fotograma de un vídeo.")
    _refuse_linked(clip, "congelar un fotograma")
    if speed_of(clip) == 0:
        raise fail("bad_argument", "Ese clip ya es un fotograma congelado.")
    grid = ctx.grid
    t = grid.snap(_int(a, "time", 0))
    duration = grid.floor(a["duration"] if a.get("duration") else FREEZE_DEFAULT_S * tb.FLICKS_PER_SECOND)
    if duration < grid.frame:
        raise fail("bad_duration", "El fotograma congelado debe durar al menos un fotograma.")
    start, end = clip["timeline_start"], clip_end(clip)
    if not start <= t <= end:
        raise fail("bad_split", "El instante a congelar debe estar dentro del clip.")
    if t - start < grid.frame:
        t = start
    elif end - t < grid.frame:
        t = end
    shown = min(t, end - grid.frame)
    source_time = clip["source_in"] + int((shown - start) * speed_of(clip))
    if start < t < end:
        _split_one(ctx, track, clip, t)
    _shift_clips(
        ctx,
        {
            c["id"]: duration
            for c in track["clips"]
            if c["timeline_start"] >= t and c is not clip or (c is clip and t == start)
        },
    )
    frozen = {
        "id": ctx.ids(),
        "media_id": clip["media_id"],
        "source_in": source_time,
        "timeline_start": t,
        "duration": duration,
        "speed": {"num": 0, "den": 1},
        "params": {k: v for k, v in (clip.get("params") or {}).items() if k in FREEZE_KEEP},
        "origin": "user",
    }
    track["clips"].append(frozen)
    _sorted(track)
    ctx.info["clip_id"] = frozen["id"]
    return "Congelar fotograma"


def audio_duck(ctx: _Ctx, a: dict) -> str:
    """Baja el volumen de los clips de música mientras hay voz: calcula los keyframes de volumen de cada clip a partir
    de los tramos con voz (`spans`, en tiempo de la línea de tiempo) y los guarda como una sola operación."""
    ids = a.get("music_clip_ids")
    spans = a.get("spans")
    if not isinstance(ids, list) or not ids:
        raise fail("bad_argument", "Elige al menos un clip de música.")
    if not isinstance(spans, list) or any(not isinstance(s, dict) or "start" not in s or "end" not in s for s in spans):
        raise fail("bad_argument", "Los tramos con voz deben ser una lista de {start, end}.")
    options = {k: a[k] for k in ducking.DEFAULTS if k in a}
    for k, v in options.items():
        if isinstance(v, bool) or not isinstance(v, int | float):
            raise fail("bad_argument", f"«{k}» debe ser un número.")
    if options.get("duck_db", -1) >= 0:
        raise fail("bad_argument", "La bajada de volumen debe ser negativa (dB).")
    pairs = [(int(s["start"]), int(s["end"])) for s in spans]
    changed = 0
    for cid in ids:
        _, clip = ctx.unlocked_clip(cid)
        points = ducking.duck_points(pairs, clip["timeline_start"], clip["duration"], **options)
        _store_automation(clip, "volume_db", automation.normalize(points))
        changed += 1 if points else 0
    ctx.info["ducked"] = changed
    if not changed:
        raise fail("nothing_to_duck", "No hay voz bajo esos clips de música: no se baja nada.")
    return f"Bajar la música bajo la voz ({changed} clip{'s' if changed != 1 else ''})"


DERIVED_AUDIO_KEYS = {"id", "path", "kind", "fingerprint", "duration", "probe", "origin", "denoised_from", "denoise"}


def audio_denoise_model(ctx: _Ctx, a: dict) -> str:
    """Los clips pasan a usar el audio limpio por modelo (DeepFilterNet3) de su medio: `derived` es
    {id del medio original: entrada del medio de audio ya generado}. El audio original no se toca."""
    ids = a.get("clip_ids") or []
    derived = a.get("derived")
    if not ids or not isinstance(derived, dict) or not derived:
        raise fail("bad_argument", "Indica los clips y el audio limpio de cada medio.")
    by_source: dict[str, dict] = {}
    for src_id, entry in derived.items():
        ctx.get_media(src_id)
        if (
            not isinstance(entry, dict)
            or not DERIVED_AUDIO_KEYS.issuperset(entry)
            or entry.get("kind") != "audio"
            or entry.get("denoised_from") != src_id
            or not all(isinstance(entry.get(k), str) and entry[k] for k in ("id", "path", "fingerprint"))
            or not isinstance(entry.get("duration"), int)
        ):
            raise fail("bad_argument", "El audio limpio no tiene el formato esperado.", str(src_id))
        by_source[src_id] = entry
        if entry["id"] not in ctx.media:
            ctx.new_media.append(entry)
            ctx.media[entry["id"]] = entry
    for cid in ids:
        _, clip = ctx.unlocked_clip(cid)
        entry = by_source.get(clip.get("media_id"))
        if entry is None:
            raise fail("bad_argument", "Falta el audio limpio del medio de uno de los clips.", cid)
        clip["params"] = {**(clip.get("params") or {}), "audio_from": entry["id"]}
    return f"Reducir el ruido con el modelo ({len(ids)} clip{'s' if len(ids) != 1 else ''})"


def clip_update(ctx: _Ctx, a: dict) -> str:
    ids = a.get("clip_ids") or ([a["clip_id"]] if a.get("clip_id") else [])
    params = a.get("params")
    if not ids or not isinstance(params, dict) or not params:
        raise fail("bad_argument", "Indica los clips y los parámetros a cambiar.")
    validate_params({k: v for k, v in params.items() if v is not None})
    if params.get("effects"):
        effects_apply.check_plugins(params["effects"])
    for cid in ids:
        _, clip = ctx.unlocked_clip(cid)
        merged = dict(clip.get("params") or {})
        for key, value in params.items():
            if value is None:
                merged.pop(key, None)  # restablecer al valor por defecto
            else:
                merged[key] = value
        clip["params"] = merged
    names = {
        "volume_db": "volumen",
        "mute_audio": "silencio",
        "opacity": "opacidad",
        "scale": "escala",
        "x": "posición",
        "y": "posición",
        "fade_in": "fundido de entrada",
        "fade_out": "fundido de salida",
        "highpass_hz": "filtro de graves",
        "lowpass_hz": "filtro de agudos",
        "hum_hz": "zumbido",
        "hum_harmonics": "zumbido",
        "color": "color",
        "denoise_db": "reducción de ruido",
        "denoise_floor_db": "reducción de ruido",
        "audio_from": "reducción de ruido por modelo",
        "eq_low_db": "ecualizador",
        "eq_mid_db": "ecualizador",
        "eq_high_db": "ecualizador",
        "eq_bands": "ecualizador paramétrico",
        "pan": "panorámica",
        "voice_fx": "efecto de voz",
        "blend_mode": "modo de fusión",
        "track_matte": "máscara de pista",
        "comp_ratio": "compresor",
        "comp_threshold_db": "compresor",
        "comp_attack_ms": "compresor",
        "comp_release_ms": "compresor",
        "comp_makeup_db": "compresor",
        "effects": "efectos",
        "mask": "máscara",
        "face_mosaic": "mosaico de caras",
        "zoom": "zoom",
        "focus_x": "zoom",
        "focus_y": "zoom",
        "rotation": "rotación",
        "flip_h": "volteo",
        "flip_v": "volteo",
        "crop_left": "recorte",
        "crop_top": "recorte",
        "crop_right": "recorte",
        "crop_bottom": "recorte",
        "anchor_x": "punto de anclaje",
        "anchor_y": "punto de anclaje",
    }
    label = ", ".join(dict.fromkeys(names[k] for k in params))
    return f"Ajustar {label}"


def settings_update(ctx: _Ctx, a: dict) -> str:
    changes = {k: a[k] for k in ("width", "height", "fps", "sample_rate", "channel") if k in a}
    if not changes:
        raise fail("bad_argument", "No hay ajustes que cambiar.")
    if "channel" in changes:
        channel = changes["channel"]
        if channel is not None and (not isinstance(channel, str) or len(channel.strip()) > 60):
            raise fail("bad_argument", "El canal debe ser un texto de hasta 60 caracteres.")
        changes["channel"] = channel.strip() or None if isinstance(channel, str) else None
    if "fps" in changes and changes["fps"] != ctx.settings["fps"] and ctx.has_clips():
        raise fail(
            "settings_locked",
            "No se pueden cambiar los fotogramas por segundo cuando ya hay clips en la línea de tiempo.",
        )
    for key in ("width", "height"):
        if key in changes and (not isinstance(changes[key], int) or not 16 <= changes[key] <= 7680):
            raise fail("bad_argument", "La resolución debe estar entre 16 y 7680 píxeles.")
    if "fps" in changes:
        fps = changes["fps"]
        if not (
            isinstance(fps, dict)
            and isinstance(fps.get("num"), int)
            and isinstance(fps.get("den"), int)
            and fps["den"] > 0
            and 10 <= Fraction(fps["num"], fps["den"]) <= 120
        ):
            raise fail("bad_argument", "Los fotogramas por segundo deben estar entre 10 y 120.")
    ctx.settings.update(changes)
    return "Ajustes del proyecto"


GRAPHIC_ORIGINS = ("user", "template", "ai_suggested", "simulated")
DEFAULT_GRAPHIC_SECONDS = 5


def _scene_from_template(ctx: _Ctx, template_id: str, params: dict | None, duration: int) -> dict:
    cat = PluginCatalog.load()
    rec = cat.get(template_id, "graphics_template")
    data = json.loads(rec.read_file(rec.entry["scene"]))
    aspect = ctx.settings["width"] / ctx.settings["height"]
    return scene_template.instantiate(
        data, rec.config_schema, params, aspect=aspect, duration=duration, plugin_id=template_id
    )


def _template_link(ctx: _Ctx, template_id: str, params: dict | None, duration: int) -> dict:
    return {
        "id": template_id,
        "params": dict(params or {}),
        "duration": duration,
        "aspect": round(ctx.settings["width"] / ctx.settings["height"], 4),
    }


def graphic_add(ctx: _Ctx, a: dict) -> str:
    """Añade un clip de gráficos: de una plantilla (`template: {id, params}`) o de una escena propia (`scene`)."""
    grid = ctx.grid
    start = grid.snap(_int(a, "start", 0))
    duration = grid.floor(a["duration"] if a.get("duration") else DEFAULT_GRAPHIC_SECONDS * tb.FLICKS_PER_SECOND)
    if duration < grid.frame:
        raise fail("bad_duration", "El gráfico es demasiado corto (menos de un fotograma).")
    origin = a.get("origin") or ("template" if a.get("template") else "user")
    if origin not in GRAPHIC_ORIGINS:
        raise fail("bad_argument", f"Procedencia no válida: {origin}.")
    link = None
    name = a.get("name")
    if a.get("template"):
        spec = a["template"]
        if not isinstance(spec, dict) or not isinstance(spec.get("id"), str):
            raise fail("bad_argument", "La plantilla debe ser {id, params}.")
        scene = _scene_from_template(ctx, spec["id"], spec.get("params"), duration)
        link = _template_link(ctx, spec["id"], spec.get("params"), duration)
        name = name or PluginCatalog.load().get(spec["id"], "graphics_template").manifest["name"]
    elif a.get("scene"):
        scene = copy.deepcopy(a["scene"])
        scene_mod.validate_scene(scene)
    else:
        raise fail("bad_argument", "Indica una plantilla o una escena.")

    if a.get("track_id"):
        track = ctx.track(a["track_id"])
        ctx.assert_unlocked(track)
        if track["kind"] != "graphics":
            raise fail("incompatible", "Los gráficos solo van en pistas de gráficos.")
        if not _is_free(track, start, start + duration):
            raise fail("overlap", "Ya hay otro gráfico en ese punto de la pista.")
    else:
        track = next(
            (
                t
                for t in ctx.tracks
                if t["kind"] == "graphics" and not t.get("locked") and _is_free(t, start, start + duration)
            ),
            None,
        )
        if track is None:
            track = _new_track(ctx, "graphics")
            _insert_track(ctx, track, None)
    clip = {
        "id": ctx.ids(),
        "media_id": None,
        "source_in": 0,
        "timeline_start": start,
        "duration": duration,
        "speed": {"num": 1, "den": 1},
        "params": {},
        "origin": origin,
        "scene": scene,
    }
    if name:
        clip["name"] = str(name)[:80]
    if link:
        clip["template"] = link
    track["clips"].append(clip)
    _sorted(track)
    ctx.info.update(clip_id=clip["id"], track_id=track["id"])
    return f"Añadir gráfico {name or ''}".strip()


def _graphic_clip(ctx: _Ctx, clip_id: str) -> dict:
    _, clip = ctx.unlocked_clip(clip_id)
    if clip.get("scene") is None:
        raise fail("bad_argument", "Ese clip no es un gráfico.")
    return clip


def graphic_update(ctx: _Ctx, a: dict) -> str:
    """Cambia los parámetros de la plantilla de un gráfico (se vuelve a generar la escena) o la sustituye entera."""
    clip = _graphic_clip(ctx, a["clip_id"])
    if "scene" in a:
        scene = copy.deepcopy(a["scene"])
        scene_mod.validate_scene(scene)
        clip["scene"] = scene
        clip.pop("template", None)
        clip["source_in"] = a.get("source_in", 0)
        return "Cambiar escena del gráfico"
    link = clip.get("template")
    if not link:
        raise fail("bad_argument", "Este gráfico no viene de una plantilla: edita sus elementos o sustituye la escena.")
    params = a.get("params")
    if not isinstance(params, dict) or not params:
        raise fail("bad_argument", "Indica los parámetros a cambiar.")
    merged = dict(link.get("params") or {})
    for key, value in params.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    clip["scene"] = _scene_from_template(ctx, link["id"], merged, clip["duration"])
    clip["source_in"] = 0
    clip["template"] = _template_link(ctx, link["id"], merged, clip["duration"])
    return "Ajustar gráfico"


def scene_node_update(ctx: _Ctx, a: dict) -> str:
    """Cambia propiedades de un elemento de la escena (texto, color, posición…). Un valor `None` quita la propiedad.
    El gráfico deja de depender de su plantilla: sus cambios a mano ya no se rehacen al cambiar la duración."""
    clip = _graphic_clip(ctx, a["clip_id"])
    props = a.get("props")
    if not isinstance(props, dict) or not props:
        raise fail("bad_argument", "Indica las propiedades a cambiar.")
    node = next((n for n, _ in scene_mod.walk(clip["scene"]["nodes"]) if n["id"] == a.get("node_id")), None)
    if node is None:
        raise fail("bad_argument", "Ese elemento no está en la escena.")
    for key, value in props.items():
        if key in ("id", "type"):
            raise fail("bad_argument", f"No se puede cambiar «{key}».")
        if value is None:
            node.pop(key, None)
        else:
            node[key] = value
    scene_mod.validate_scene(clip["scene"])
    clip.pop("template", None)
    return "Editar elemento del gráfico"


TRANSITION_DEFAULT_S = 0.5


def transition_set(ctx: _Ctx, a: dict) -> str:
    """Pone (o cambia) la transición que une un clip con el anterior de su pista (deben estar pegados)."""
    track, clip = ctx.unlocked_clip(a["clip_id"])
    plugin = a.get("plugin")
    if not isinstance(plugin, str):
        raise fail("bad_argument", "Indica el plugin de la transición.")
    PluginCatalog.load().resolve(plugin, "transition", a.get("params"))
    grid = ctx.grid
    duration = grid.snap(a["duration"] if a.get("duration") else int(TRANSITION_DEFAULT_S * tb.FLICKS_PER_SECOND))
    clip["transition"] = {"plugin": plugin, "duration": duration, "params": dict(a.get("params") or {})}
    return "Transición"


def transition_remove(ctx: _Ctx, a: dict) -> str:
    _, clip = ctx.unlocked_clip(a["clip_id"])
    if not clip.pop("transition", None):
        raise fail("bad_argument", "Ese clip no tiene transición.")
    return "Quitar transición"


def _refresh_graphics(ctx: _Ctx) -> None:
    """Los gráficos que vienen de una plantilla se rehacen si su duración (o la proporción del proyecto) cambió: la
    entrada y la salida animadas siempre quedan al principio y al final del clip."""
    aspect = round(ctx.settings["width"] / ctx.settings["height"], 4)
    for track in ctx.tracks:
        for clip in track["clips"]:
            link = clip.get("template")
            if not link or clip.get("scene") is None:
                continue
            if link.get("duration") == clip["duration"] and link.get("aspect") == aspect:
                continue
            try:
                clip["scene"] = _scene_from_template(ctx, link["id"], link.get("params"), clip["duration"])
            except VeditError:
                continue  # la plantilla ya no está disponible: se conserva la escena que había
            clip["source_in"] = 0
            clip["template"] = _template_link(ctx, link["id"], link.get("params"), clip["duration"])


def _prune_transitions(ctx: _Ctx) -> None:
    """Quita las transiciones cuyo clip anterior ya no está pegado (se movió, recortó o borró)."""
    removed = 0
    for track in ctx.tracks:
        clips = sorted(track["clips"], key=lambda c: c["timeline_start"])
        for i, clip in enumerate(clips):
            if clip.get("transition") and (i == 0 or clip_end(clips[i - 1]) != clip["timeline_start"]):
                del clip["transition"]
                removed += 1
    if removed:
        ctx.info["transitions_removed"] = removed


def profile_set(ctx: _Ctx, a: dict) -> str:
    """Guarda (o quita) la instantánea del perfil de edición del proyecto."""
    snapshot = a.get("profile")
    try:
        profiles.check_snapshot(snapshot)
    except VeditError as exc:
        raise fail("bad_profile", exc.user_message, exc.detail) from exc
    if snapshot is None:
        if "editing_profile" not in ctx.settings:
            raise fail("no_change", "El proyecto no tiene perfil.")
        ctx.settings.pop("editing_profile")
        return "Quitar perfil de edición"
    ctx.settings["editing_profile"] = copy.deepcopy(snapshot)
    return f"Perfil de edición: {snapshot['profile']['name']}"


def profile_update(ctx: _Ctx, a: dict) -> str:
    """Cambia una sección de la instantánea del perfil del proyecto (queda marcada como editada)."""
    snapshot = ctx.settings.get("editing_profile")
    if not snapshot:
        raise fail("bad_profile", "El proyecto no tiene un perfil aplicado.")
    values = a.get("values")
    if not isinstance(values, dict) or not values:
        raise fail("bad_argument", "Indica los ajustes a cambiar.")
    try:
        ctx.settings["editing_profile"] = profiles.update_snapshot(snapshot, a["section"], values)
    except VeditError as exc:
        raise fail("bad_profile", exc.user_message, exc.detail) from exc
    return f"Ajustar perfil ({a['section']})"


OPS: dict[str, Callable[[_Ctx, dict], str]] = {
    "profile.set": profile_set,
    "profile.update": profile_update,
    "graphic.add": graphic_add,
    "graphic.update": graphic_update,
    "scene.node.update": scene_node_update,
    "transition.set": transition_set,
    "transition.remove": transition_remove,
    "track.add": track_add,
    "track.remove": track_remove,
    "track.update": track_update,
    "track.move": track_move,
    "clip.add": clip_add,
    "clip.paste": clip_paste,
    "clip.paste_attributes": clip_paste_attributes,
    "clip.detach_audio": clip_detach_audio,
    "clip.group": clip_group,
    "clip.ungroup": clip_ungroup,
    "clip.split_screen": clip_split_screen,
    "clip.stabilize": clip_stabilize,
    "clip.split_at": clip_split_at,
    "clip.multicam": clip_multicam,
    "clip.switch_angle": clip_switch_angle,
    "clip.reverse": clip_reverse,
    "marker.add": marker_add,
    "marker.update": marker_update,
    "marker.delete": marker_delete,
    "clip.link": clip_link,
    "clip.unlink": clip_unlink,
    "clip.move": clip_move,
    "clip.trim": clip_trim,
    "clip.split": clip_split,
    "clip.delete": clip_delete,
    "clip.update": clip_update,
    "version.save": version_save,
    "version.add": version_add,
    "version.restore": version_restore,
    "version.rename": version_rename,
    "version.delete": version_delete,
    "clip.speed": clip_speed,
    "clip.range_effect": clip_range_effect,
    "clip.range_effect_remove": clip_range_effect_remove,
    "clip.speed_ramp": clip_speed_ramp,
    "clip.speed_ramp_clear": clip_speed_ramp_clear,
    "audio.duck": audio_duck,
    "audio.denoise_model": audio_denoise_model,
    "clip.freeze": clip_freeze,
    "clip.automation.set": clip_automation_set,
    "clip.automation.point": clip_automation_point,
    "clip.automation.remove": clip_automation_remove,
    "clip.animate": clip_animate,
    "timeline.remove_ranges": timeline_remove_ranges,
    "settings.update": settings_update,
}


def _diff(doc: dict, ctx: _Ctx) -> list[dict]:
    patch: list[dict] = [
        {"op": "replace", "path": f"/media/{i}", "value": ctx.updated_media[m["id"]]}
        for i, m in enumerate(doc["media"])
        if m["id"] in ctx.updated_media and ctx.updated_media[m["id"]] != m
    ]
    patch += [{"op": "add", "path": "/media/-", "value": m} for m in ctx.new_media]
    if ctx.settings != doc["settings"]:
        patch.append({"op": "replace", "path": "/settings", "value": ctx.settings})
    old = doc["timeline"]["tracks"]
    if [t["id"] for t in old] == [t["id"] for t in ctx.tracks]:
        patch += [
            {"op": "replace", "path": f"/timeline/tracks/{i}", "value": new}
            for i, (before, new) in enumerate(zip(old, ctx.tracks, strict=True))
            if before != new
        ]
    elif old != ctx.tracks:
        patch.append({"op": "replace", "path": "/timeline/tracks", "value": ctx.tracks})
    old_markers = doc["timeline"].get("markers")
    if old_markers is None and ctx.markers:
        patch.append({"op": "add", "path": "/timeline/markers", "value": ctx.markers})
    elif old_markers is not None and old_markers != ctx.markers:
        patch.append({"op": "replace", "path": "/timeline/markers", "value": ctx.markers})
    patch += _diff_captions(doc, ctx)
    patch += _diff_versions(doc, ctx)
    old_seqs = doc.get("sequences")
    if old_seqs is None and ctx.sequences:
        patch.append({"op": "add", "path": "/sequences", "value": ctx.sequences})
    elif old_seqs is not None and old_seqs != ctx.sequences:
        patch += _diff_list("/sequences", old_seqs, ctx.sequences)
    old_folders = doc.get("media_folders")
    if old_folders is None and ctx.media_folders:
        patch.append({"op": "add", "path": "/media_folders", "value": ctx.media_folders})
    elif old_folders is not None and old_folders != ctx.media_folders:
        patch.append({"op": "replace", "path": "/media_folders", "value": ctx.media_folders})
    return patch


def _diff_list(path: str, old: list, new: list) -> list[dict]:
    """Parche mínimo entre dos listas de elementos con `id`: reemplaza los cambiados si los ids coinciden; si no,
    quita y añade solo la zona intermedia (se conservan el prefijo y el sufijo comunes)."""
    if [x["id"] for x in old] == [x["id"] for x in new]:
        return [
            {"op": "replace", "path": f"{path}/{i}", "value": b}
            for i, (a, b) in enumerate(zip(old, new, strict=True))
            if a != b
        ]
    pre = 0
    while pre < min(len(old), len(new)) and old[pre] == new[pre]:
        pre += 1
    suf = 0
    while suf < min(len(old), len(new)) - pre and old[len(old) - 1 - suf] == new[len(new) - 1 - suf]:
        suf += 1
    patch = [{"op": "remove", "path": f"{path}/{pre + k}"} for k in reversed(range(len(old) - pre - suf))]
    patch += [{"op": "add", "path": f"{path}/{pre + k}", "value": v} for k, v in enumerate(new[pre : len(new) - suf])]
    return patch


def _diff_versions(doc: dict, ctx: _Ctx) -> list[dict]:
    old = doc.get("versions")
    if old is None:
        return [{"op": "add", "path": "/versions", "value": ctx.versions}] if ctx.versions else []
    return _diff_list("/versions", old, ctx.versions) if old != ctx.versions else []


def _diff_captions(doc: dict, ctx: _Ctx) -> list[dict]:
    patch: list[dict] = []
    old = doc.get("captions")
    if not ctx.captions_touched:
        pass  # la operación no tocó los subtítulos
    elif old is None:
        if ctx.captions:
            patch.append({"op": "add", "path": "/captions", "value": ctx.captions})
    elif old != ctx.captions:
        if [s["id"] for s in old] == [s["id"] for s in ctx.captions]:
            for i, (a, b) in enumerate(zip(old, ctx.captions, strict=True)):
                if a == b:
                    continue
                rest_a, rest_b = (
                    {k: v for k, v in a.items() if k != "segments"},
                    {k: v for k, v in b.items() if k != "segments"},
                )
                if rest_a != rest_b:
                    patch.append({"op": "replace", "path": f"/captions/{i}", "value": b})
                else:
                    patch += _diff_list(f"/captions/{i}/segments", a["segments"], b["segments"])
        else:
            patch += _diff_list("/captions", old, ctx.captions)
    if ctx.caption_style != doc.get("caption_style") and ctx.caption_style is not None:
        patch.append(
            {"op": "replace" if "caption_style" in doc else "add", "path": "/caption_style", "value": ctx.caption_style}
        )
    return patch


# Operaciones que valen dentro de un clip compuesto (las de pistas y clips); las del proyecto (marcadores, subtítulos,
# medios, ajustes, versiones) son del montaje principal.
SCOPED_OPS = ("clip.", "track.", "timeline.", "transition.", "graphic.", "scene.")


def _scoped_view(doc: dict, sequence_id: str) -> dict:
    """El documento con las pistas de la secuencia en lugar de las de la línea de tiempo principal."""
    seq = next((s for s in doc.get("sequences") or [] if s["id"] == sequence_id), None)
    if seq is None:
        raise fail("unknown_sequence", "Ese clip compuesto ya no existe.", sequence_id)
    return {**doc, "timeline": {**doc["timeline"], "tracks": seq["tracks"]}}


def _prune_sequences(ctx: _Ctx) -> None:
    """Quita las secuencias que ya no usa ningún clip compuesto (se borró o se deshizo el último)."""
    by_id = {s["id"]: s for s in ctx.sequences}
    used: set[str] = set()
    pending = list(sequence_refs(ctx.tracks))
    while pending:
        sid = pending.pop()
        if sid in used or sid not in by_id:
            continue
        used.add(sid)
        pending += sequence_refs(by_id[sid]["tracks"])
    ctx.sequences = [s for s in ctx.sequences if s["id"] in used]


def apply_edit(doc: dict, edit: dict, ids: IdFactory = _new_id) -> EditResult:
    """Calcula una edición. No modifica `doc`. Lanza TimelineError si la edición no es válida."""
    name = edit.get("op")
    if "captions.set" not in OPS:
        # Registro diferido de las operaciones de subtítulos (evita una importación circular con vedit_engine.captions).
        from ..captions.ops import register

        register(OPS)
    if "media.section.add" not in OPS:
        from .sections import register as register_sections

        register_sections(OPS)
    if "media.organize" not in OPS:
        from .library import register as register_library

        register_library(OPS)
    if "clip.compound" not in OPS:
        from .nesting import register as register_nesting

        register_nesting(OPS)
    handler = OPS.get(name)
    if handler is None:
        raise fail("unknown_op", f"Operación de edición desconocida: {name}")
    scope = edit.get("sequence")
    if scope is not None and not name.startswith(SCOPED_OPS):
        raise fail("not_in_sequence", "Esa operación no se puede hacer dentro de un clip compuesto: vuelve al montaje principal.")
    # Dentro de un clip compuesto (`sequence`), la operación ve las pistas de esa secuencia como si fueran la línea de
    # tiempo; al terminar vuelven a la secuencia. Así todas las operaciones de clips y pistas valen dentro.
    ctx = _Ctx(_scoped_view(doc, scope) if scope is not None else doc, ids)
    ctx.scoped = scope is not None
    try:
        label = handler(ctx, edit)
    except KeyError as exc:
        raise fail("bad_argument", f"Falta el argumento {exc} en «{name}».") from exc
    _normalize_links(ctx)
    _normalize_groups(ctx)
    _refresh_graphics(ctx)
    _refresh_animations(ctx)
    _prune_transitions(ctx)
    if scope is not None:
        ctx.sequence(scope)["tracks"] = ctx.tracks
        ctx.tracks = copy.deepcopy(doc["timeline"]["tracks"])
    _prune_sequences(ctx)
    validate_semantics(ctx.result_doc())
    patch = _diff(doc, ctx)
    if not patch:
        raise fail("no_change", "La operación no cambia nada.")
    return EditResult(label=label, patch=patch, info=ctx.info)


__all__ = ["OPS", "EditResult", "apply_edit", "validate_params"]
