"""Secciones de un medio (M02/M05): tramos con nombre del medio ORIGINAL que se guardan en el proyecto.

El medio original nunca cambia (es el respaldo, la «capa original»): una sección solo marca un tramo de su tiempo de origen
(entrada y salida). Se pueden tener muchas por medio, añadirlas a la línea de tiempo juntas o por separado y borrarlas sin
tocar nada más. Son operaciones normales: deshacibles y validadas.
"""

from __future__ import annotations

import copy

from vedit_core import timebase as tb

from .model import fail

MAX_SECTIONS = 500
MIN_SECTION_S = 0.1  # una sección dura al menos 0,1 s
SECTION_ORIGINS = ("user", "split", "highlight", "scene")


def _media(ctx, media_id: str) -> dict:
    """Copia editable del medio (el documento original no se toca hasta aplicar el parche)."""
    media = ctx.get_media(media_id)
    if media["kind"] == "image":
        raise fail("bad_argument", "Una imagen no tiene secciones.")
    if media_id not in ctx.updated_media:
        ctx.updated_media[media_id] = copy.deepcopy(media)
        ctx.media[media_id] = ctx.updated_media[media_id]
    return ctx.updated_media[media_id]


def _check_range(media: dict, start, end) -> tuple[int, int]:
    if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int):
        raise fail("bad_argument", "La entrada y la salida deben ser tiempos válidos.")
    duration = media.get("duration", 0)
    if start < 0 or end > duration:
        raise fail("out_of_media", "La sección se sale de la duración del medio.")
    if end - start < int(MIN_SECTION_S * tb.FLICKS_PER_SECOND):
        raise fail(
            "bad_duration", f"Una sección dura al menos {MIN_SECTION_S:g} s: la salida debe ir después de la entrada."
        )
    return start, end


def _name(value, default: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 80:
        raise fail("bad_argument", "El nombre de la sección debe tener entre 1 y 80 caracteres.")
    return value.strip()


def _new(ctx, media: dict, start, end, name, origin, extra=None) -> dict:
    if origin not in SECTION_ORIGINS:
        raise fail("bad_argument", "Origen de sección no válido.")
    start, end = _check_range(media, start, end)
    sections = media.setdefault("sections", [])
    if len(sections) >= MAX_SECTIONS:
        raise fail("too_many", f"Un medio admite hasta {MAX_SECTIONS} secciones.")
    section = {
        "id": ctx.ids(),
        "name": _name(name, f"Sección {len(sections) + 1}"),
        "start": start,
        "end": end,
        "origin": origin,
    }
    if extra:
        section.update(extra)
    sections.append(section)
    return section


def section_add(ctx, a: dict) -> str:
    media = _media(ctx, a["media_id"])
    section = _new(ctx, media, a.get("start"), a.get("end"), a.get("name"), a.get("origin", "user"))
    ctx.info["section_id"] = section["id"]
    return f"Guardar la sección «{section['name']}»"


def section_add_many(ctx, a: dict) -> str:
    items = a.get("sections")
    if not isinstance(items, list) or not items:
        raise fail("bad_argument", "Indica las secciones que guardar.")
    media = _media(ctx, a["media_id"])
    ids = []
    for item in items:
        if not isinstance(item, dict):
            raise fail("bad_argument", "Cada sección debe ser {start, end, name}.")
        extra = {k: item[k] for k in ("score", "reasons", "text") if k in item}
        ids.append(
            _new(ctx, media, item.get("start"), item.get("end"), item.get("name"), a.get("origin", "user"), extra)["id"]
        )
    ctx.info["section_ids"] = ids
    return f"Guardar {len(ids)} secciones"


def _find(media: dict, section_id: str) -> dict:
    for s in media.get("sections", []):
        if s["id"] == section_id:
            return s
    raise fail("unknown_section", "Esa sección no existe.", str(section_id))


def section_update(ctx, a: dict) -> str:
    media = _media(ctx, a["media_id"])
    section = _find(media, a["section_id"])
    changed = []
    if "name" in a:
        section["name"] = _name(a["name"], section["name"])
        changed.append("nombre")
    if "start" in a or "end" in a:
        section["start"], section["end"] = _check_range(
            media, a.get("start", section["start"]), a.get("end", section["end"])
        )
        changed.append("entrada y salida")
    if not changed:
        raise fail("bad_argument", "No hay nada que cambiar en la sección.")
    return f"Sección «{section['name']}»: {', '.join(changed)}"


def section_delete(ctx, a: dict) -> str:
    media = _media(ctx, a["media_id"])
    ids = a.get("section_ids") or ([a["section_id"]] if a.get("section_id") else [])
    if not ids:
        raise fail("bad_argument", "Indica qué secciones quitar.")
    known = {s["id"] for s in media.get("sections", [])}
    missing = [i for i in ids if i not in known]
    if missing:
        raise fail("unknown_section", "Esa sección no existe.", missing[0])
    media["sections"] = [s for s in media["sections"] if s["id"] not in set(ids)]
    if not media["sections"]:
        media.pop("sections")
    return f"Quitar {len(ids)} sección{'es' if len(ids) != 1 else ''}"


def sections_to_timeline(ctx, a: dict) -> str:
    """Añade las secciones elegidas a la línea de tiempo, una tras otra (en el orden pedido), como clips normales del
    medio con su entrada y duración. El medio y sus secciones no cambian."""
    from .model import clip_end
    from .ops import clip_add

    media = ctx.get_media(a["media_id"])
    ids = a.get("section_ids")
    if not isinstance(ids, list) or not ids:
        raise fail("bad_argument", "Indica qué secciones añadir.")
    by_id = {s["id"]: s for s in media.get("sections", [])}
    chosen = []
    for sid in ids:
        if sid not in by_id:
            raise fail("unknown_section", "Esa sección no existe.", str(sid))
        chosen.append(by_id[sid])
    gap = a.get("gap", 0)
    if isinstance(gap, bool) or not isinstance(gap, int) or gap < 0:
        raise fail("bad_argument", "La separación entre secciones debe ser un tiempo válido.")
    if "start" in a and a["start"] is not None:
        cursor = ctx.grid.snap(a["start"])
    else:
        cursor = max((clip_end(c) for t in ctx.tracks for c in t["clips"]), default=0)
    clip_ids = []
    for section in chosen:
        before = {c["id"] for t in ctx.tracks for c in t["clips"]}
        clip_add(
            ctx,
            {
                "media_id": a["media_id"],
                "start": cursor,
                "source_in": section["start"],
                "duration": section["end"] - section["start"],
                "track_id": a.get("track_id"),
                "name": section["name"],
                "adopt_settings": True,
            },
        )
        new_clip = next(c for t in ctx.tracks for c in t["clips"] if c["id"] not in before)
        clip_ids.append(new_clip["id"])
        cursor = clip_end(new_clip) + gap
    ctx.info["clip_ids"] = clip_ids
    return f"Añadir {len(chosen)} sección{'es' if len(chosen) != 1 else ''} a la línea de tiempo"


def register(ops: dict) -> None:
    ops.update(
        {
            "media.section.to_timeline": sections_to_timeline,
            "media.section.add": section_add,
            "media.section.add_many": section_add_many,
            "media.section.update": section_update,
            "media.section.delete": section_delete,
        }
    )
