"""Clips compuestos (secuencias anidadas, Fase 11): crear uno con los clips elegidos, deshacerlo y renombrarlo.

Un clip compuesto es un clip de una pista de vídeo con `sequence` = id de una secuencia del proyecto (`doc.sequences`):
su imagen y su sonido son el montaje de esa secuencia. Lo que se haga al compuesto (moverlo, recortarlo, transformarlo,
darle opacidad, efectos, fundidos o velocidad) afecta al conjunto. Para editar lo de dentro, las operaciones de clips y
pistas aceptan `sequence` (ver `apply_edit`). Las secuencias que ya no usa ningún compuesto se quitan solas.
"""

from __future__ import annotations

import copy
from collections.abc import Callable

from .model import AUDIO_TRACK_KINDS, clip_end, fail, speed_of
from .ops import _Ctx, _cut_clip, _insert_track, _sorted, _with_companions

# Lo que se copia de una pista al crear su gemela dentro de la secuencia (el sonido y la visibilidad se conservan).
TRACK_KEYS = ("kind", "name", "muted", "hidden", "volume_db", "pan")
NAME_MAX = 120


def _clean_name(raw: object) -> str:
    name = raw.strip() if isinstance(raw, str) else ""
    if not name or len(name) > NAME_MAX:
        raise fail("bad_argument", f"El nombre del clip compuesto debe tener entre 1 y {NAME_MAX} caracteres.")
    return name


def _free_name(ctx: _Ctx) -> str:
    taken = {s["name"].casefold() for s in ctx.sequences}
    n = len(ctx.sequences) + 1
    while f"clip compuesto {n}" in taken:
        n += 1
    return f"Clip compuesto {n}"


def clip_compound(ctx: _Ctx, a: dict) -> str:
    """Convierte los clips elegidos (y los vinculados o agrupados con ellos) en un clip compuesto en la pista de vídeo
    más alta de la selección, en el mismo tramo. Dentro, cada pista conserva su tipo, nombre, volumen y panorámica."""
    ids = a.get("clip_ids")
    if not isinstance(ids, list) or not ids:
        raise fail("bad_argument", "Elige los clips que formarán el clip compuesto.")
    ids = _with_companions(ctx, [str(i) for i in ids])
    chosen = [ctx.unlocked_clip(cid) for cid in ids]
    name = _clean_name(a["name"]) if a.get("name") is not None else _free_name(ctx)
    if name.casefold() in {s["name"].casefold() for s in ctx.sequences}:
        raise fail("bad_sequence", f"Ya hay un clip compuesto con el nombre «{name}».")
    order = {t["id"]: i for i, t in enumerate(ctx.tracks)}
    source_tracks = sorted({t["id"]: t for t, _ in chosen}.values(), key=lambda t: order[t["id"]])
    target = next((t for t in source_tracks if t["kind"] == "video"), None)
    if target is None:
        raise fail("bad_argument", "Para crear un clip compuesto, incluye al menos un clip de una pista de vídeo.")
    start = min(c["timeline_start"] for _, c in chosen)
    end = max(clip_end(c) for _, c in chosen)
    moving = {c["id"] for _, c in chosen}
    blocking = [
        c for c in target["clips"] if c["id"] not in moving and c["timeline_start"] < end and start < clip_end(c)
    ]
    if blocking:
        raise fail(
            "overlap",
            "En la pista del clip compuesto hay clips sin elegir dentro de ese tramo: elígelos también o muévelos.",
            blocking[0]["id"],
        )
    inner: list[dict] = []
    for track in source_tracks:
        twin = {"id": ctx.ids(), **{k: track[k] for k in TRACK_KEYS if k in track}, "clips": []}
        for clip in [c for c in track["clips"] if c["id"] in moving]:
            track["clips"].remove(clip)
            clip["timeline_start"] -= start
            twin["clips"].append(clip)
        _sorted(twin)
        for i, clip in enumerate(twin["clips"]):  # una transición cuyo clip anterior se quedó fuera no tiene sentido
            if clip.get("transition") and (i == 0 or clip_end(twin["clips"][i - 1]) != clip["timeline_start"]):
                del clip["transition"]
        inner.append(twin)
    seq = {"id": ctx.ids(), "name": name, "tracks": inner}
    ctx.sequences.append(seq)
    compound = {"id": ctx.ids(), "media_id": None, "sequence": seq["id"], "source_in": 0,
                "timeline_start": start, "duration": end - start, "name": name}  # fmt: skip
    target["clips"].append(compound)
    _sorted(target)
    ctx.info.update({"clip_id": compound["id"], "sequence_id": seq["id"], "moved": len(moving)})
    return f"Crear «{name}» ({len(moving)} clips)"


# Lo que el compuesto no puede repartir entre sus clips al deshacerlo sin cambiar lo que se ve u oye.
_KEEP_ON_UNCOMPOUND = ("name",)


def clip_uncompound(ctx: _Ctx, a: dict) -> str:
    """Devuelve a la línea de tiempo los clips del compuesto, en su sitio y recortados al tramo que mostraba. La primera
    pista de vídeo de dentro ocupa la pista del compuesto; las demás se insertan como pistas nuevas en el mismo orden.
    Si la secuencia la usa otro clip compuesto, se copian sus clips (con ids nuevos) y la secuencia se conserva."""
    track, clip = ctx.unlocked_clip(a["clip_id"])
    if not clip.get("sequence"):
        raise fail("bad_argument", "Ese clip no es un clip compuesto.")
    params = {k: v for k, v in (clip.get("params") or {}).items() if v not in (None, [], {})}
    if params or clip.get("automation") or clip.get("transition") or speed_of(clip) != 1:
        raise fail(
            "compound_has_settings",
            "El clip compuesto tiene ajustes propios (transformación, opacidad, efectos, color, fundidos, velocidad, "
            "transición o keyframes) que no se pueden repartir entre sus clips: quítalos antes de deshacerlo.",
            clip["id"],
        )
    seq = ctx.sequence(clip["sequence"])
    shared = any(
        c.get("sequence") == seq["id"] and c is not clip
        for tracks in [ctx.tracks, *(s["tracks"] for s in ctx.sequences)]
        for t in tracks
        for c in t["clips"]
    )
    remap: dict[tuple[str, str], str] = {}

    def renamed(kind: str, old: str) -> str:
        if not shared:
            return old
        return remap.setdefault((kind, old), ctx.ids())

    window_lo = clip["source_in"]
    window_hi = clip["source_in"] + clip["duration"]
    offset = clip["timeline_start"] - window_lo
    track["clips"].remove(clip)
    inner = copy.deepcopy(seq["tracks"])
    first_video = next((i for i, t in enumerate(inner) if t["kind"] == "video"), None)
    index = ctx.tracks.index(track)
    above: list[dict] = []
    below: list[dict] = []
    moved = 0
    for i, src in enumerate(inner):
        pieces: list[dict] = []
        for c in src["clips"]:
            media = ctx.media.get(c.get("media_id"))
            is_image = bool(media) and media["kind"] == "image"
            for piece in _cut_clip(ctx, c, [(-(1 << 62), window_lo), (window_hi, 1 << 62)], False, is_image):
                piece["timeline_start"] += offset
                piece["id"] = renamed("clip", piece["id"]) if piece["id"] == c["id"] else piece["id"]
                for key in ("link", "group"):
                    if piece.get(key):
                        piece[key] = renamed(key, piece[key])
                if piece.get("ramp"):
                    piece["ramp"] = {**piece["ramp"], "id": renamed("ramp", piece["ramp"]["id"])}
                pieces.append(piece)
        if not pieces:
            continue
        moved += len(pieces)
        if i == first_video:
            track["clips"].extend(pieces)
            _sorted(track)
            continue
        twin = {**{k: v for k, v in src.items() if k != "clips"}, "id": renamed("track", src["id"]), "clips": pieces}
        _sorted(twin)
        (above if first_video is None or i < first_video else below).append(twin)
    for offset_i, twin in enumerate(above):
        _insert_track(ctx, twin, index + offset_i)
    after = ctx.tracks.index(track) + 1
    audio = [t for t in below if t["kind"] in AUDIO_TRACK_KINDS]
    for offset_i, twin in enumerate([t for t in below if t["kind"] not in AUDIO_TRACK_KINDS] + audio):
        _insert_track(ctx, twin, after + offset_i)
    ctx.info.update({"moved": moved})
    return f"Deshacer «{seq['name']}»"


def sequence_rename(ctx: _Ctx, a: dict) -> str:
    """Cambia el nombre de un clip compuesto (de su secuencia: lo ven todos los clips que la usan)."""
    seq = ctx.sequence(a["sequence_id"])
    name = _clean_name(a.get("name"))
    if name.casefold() in {s["name"].casefold() for s in ctx.sequences if s is not seq}:
        raise fail("bad_sequence", f"Ya hay un clip compuesto con el nombre «{name}».")
    if name == seq["name"]:
        raise fail("no_change", "El clip compuesto ya tiene ese nombre.")
    seq["name"] = name
    for tracks in [ctx.tracks, *(s["tracks"] for s in ctx.sequences)]:
        for t in tracks:
            for c in t["clips"]:
                if c.get("sequence") == seq["id"]:
                    c["name"] = name
    return "Renombrar clip compuesto"


def register(ops: dict[str, Callable[[_Ctx, dict], str]]) -> None:
    ops["clip.compound"] = clip_compound
    ops["clip.uncompound"] = clip_uncompound
    ops["sequence.rename"] = sequence_rename
