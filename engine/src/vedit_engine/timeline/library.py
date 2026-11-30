"""Organizar la biblioteca de medios (Fase 11): carpetas, etiquetas y favoritos.

Solo cambian datos del proyecto (los archivos no se tocan ni se mueven). Una carpeta existe aunque esté vacía
(`media_folders`); cada medio puede estar en una (`folder`), llevar etiquetas (`tags`) y ser favorito (`favorite`).
Son operaciones normales: deshacibles y validadas.
"""

from __future__ import annotations

import copy

from .model import fail

MAX_FOLDERS = 200
MAX_NAME = 60
MAX_TAGS = 20
MAX_TAG = 30


def _clean(value: object, what: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise fail("bad_argument", f"{what} debe tener entre 1 y {limit} caracteres.")
    return " ".join(value.split())


def _find(names: list[str], name: str) -> str | None:
    """Carpeta existente con ese nombre sin distinguir mayúsculas (o None)."""
    return next((n for n in names if n.casefold() == name.casefold()), None)


def _media(ctx, media_id: str) -> dict:
    media = ctx.get_media(media_id)
    if media_id not in ctx.updated_media:
        ctx.updated_media[media_id] = copy.deepcopy(media)
        ctx.media[media_id] = ctx.updated_media[media_id]
    return ctx.updated_media[media_id]


def _ensure_folder(ctx, name: str) -> str:
    found = _find(ctx.media_folders, name)
    if found:
        return found
    if len(ctx.media_folders) >= MAX_FOLDERS:
        raise fail("too_many", f"La biblioteca admite hasta {MAX_FOLDERS} carpetas.")
    ctx.media_folders.append(name)
    return name


def media_organize(ctx, a: dict) -> str:
    """Carpeta (`folder`: nombre o None para sacarlos), favorito y etiquetas (`add_tags`, `remove_tags`) de varios medios."""
    ids = a.get("media_ids") or []
    if not isinstance(ids, list) or not ids:
        raise fail("bad_argument", "Elige al menos un medio.")
    folder = None
    if "folder" in a and a["folder"] is not None:
        folder = _ensure_folder(ctx, _clean(a["folder"], "El nombre de la carpeta", MAX_NAME))
    add = [_clean(t, "Una etiqueta", MAX_TAG) for t in a.get("add_tags") or []]
    remove = {_clean(t, "Una etiqueta", MAX_TAG).casefold() for t in a.get("remove_tags") or []}
    if "favorite" in a and not isinstance(a["favorite"], bool):
        raise fail("bad_argument", "«favorite» debe ser sí o no.")
    for mid in dict.fromkeys(ids):
        m = _media(ctx, mid)
        if "folder" in a:
            if folder is None:
                m.pop("folder", None)
            else:
                m["folder"] = folder
        if "favorite" in a:
            if a["favorite"]:
                m["favorite"] = True
            else:
                m.pop("favorite", None)
        if add or remove:
            tags = [t for t in m.get("tags") or [] if t.casefold() not in remove]
            for t in add:
                if t.casefold() not in {x.casefold() for x in tags}:
                    tags.append(t)
            if len(tags) > MAX_TAGS:
                raise fail("too_many", f"Un medio admite hasta {MAX_TAGS} etiquetas.")
            if tags:
                m["tags"] = tags
            else:
                m.pop("tags", None)
    n = len(set(ids))
    what = "medio" if n == 1 else f"{n} medios"
    if "folder" in a and len(a) <= 3:
        return f"Mover {what} a «{folder}»" if folder else f"Sacar {what} de su carpeta"
    if "favorite" in a and len(a) <= 3:
        return f"{'Marcar' if a['favorite'] else 'Desmarcar'} {what} como favorito"
    return f"Etiquetas de {what}" if (add or remove) and len(a) <= 4 else f"Organizar {what}"


def folder_add(ctx, a: dict) -> str:
    name = _clean(a.get("name"), "El nombre de la carpeta", MAX_NAME)
    if _find(ctx.media_folders, name):
        raise fail("duplicate", f"Ya hay una carpeta «{name}».")
    _ensure_folder(ctx, name)
    return f"Crear la carpeta «{name}»"


def folder_rename(ctx, a: dict) -> str:
    old = _find(ctx.media_folders, _clean(a.get("name"), "El nombre de la carpeta", MAX_NAME))
    if old is None:
        raise fail("unknown_folder", "Esa carpeta no existe.")
    new = _clean(a.get("new_name"), "El nombre nuevo", MAX_NAME)
    clash = _find(ctx.media_folders, new)
    if clash and clash != old:
        raise fail("duplicate", f"Ya hay una carpeta «{new}».")
    ctx.media_folders[ctx.media_folders.index(old)] = new
    for mid, m in list(ctx.media.items()):
        if m.get("folder") == old:
            _media(ctx, mid)["folder"] = new
    return f"Renombrar la carpeta «{old}» a «{new}»"


def folder_delete(ctx, a: dict) -> str:
    """Borra la carpeta; sus medios se quedan en la biblioteca, sin carpeta."""
    old = _find(ctx.media_folders, _clean(a.get("name"), "El nombre de la carpeta", MAX_NAME))
    if old is None:
        raise fail("unknown_folder", "Esa carpeta no existe.")
    ctx.media_folders.remove(old)
    for mid, m in list(ctx.media.items()):
        if m.get("folder") == old:
            _media(ctx, mid).pop("folder", None)
    return f"Borrar la carpeta «{old}»"


def register(ops: dict) -> None:
    ops.update({
        "media.organize": media_organize,
        "media.folder.add": folder_add,
        "media.folder.rename": folder_rename,
        "media.folder.delete": folder_delete,
    })  # fmt: skip
