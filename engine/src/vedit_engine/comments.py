"""Comentarios de revisión por marca de tiempo (M14, parte determinista).

Cada comentario se ancla al instante del MEDIO de origen que había bajo el cabezal; así sigue señalando
el mismo contenido aunque el montaje cambie. Si esa sección se elimina, el comentario queda «huérfano»
en su última posición conocida. La interpretación por IA llega en la Fase 7: aquí solo se registran y
se gestionan estados.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from .timeline.mapping import clips_at, locate_source, timeline_to_source
from .timeline.model import fail
from .timeline.ops import EditResult

COMMENT_TYPES = ("general", "cut", "captions", "audio", "graphic", "color", "other")
COMMENT_STATUSES = ("pending", "processed", "accepted", "rejected")
TYPE_LABELS = {
    "general": "General",
    "cut": "Corte",
    "captions": "Subtítulos",
    "audio": "Audio",
    "graphic": "Gráfico",
    "color": "Color",
    "other": "Otro",
}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 40 else text[:37] + "…"


def _anchor(doc: dict, t: int) -> dict | None:
    """Ancla al clip más alto bajo el cabezal que tenga medio de origen."""
    for _track, clip in clips_at(doc, t):
        if clip.get("media_id"):
            return {"media_id": clip["media_id"], "clip_id": clip["id"], "source_time": timeline_to_source(clip, t)}
    return None


ATTACHMENT_KINDS = ("image", "sticker")
# Posiciones en el cuadro (3×3) para la imagen o el sticker de un comentario (etapa 11 del plan A–H).
POSITIONS = (
    "top_left", "top", "top_right", "left", "center", "right", "bottom_left", "bottom", "bottom_right",
)  # fmt: skip
STICKER_PREFIXES = ("builtin.graphics.sticker-", "builtin.graphics.arrow")


def check_attachment(doc: dict, attachment) -> dict | None:
    """Valida el adjunto de un comentario (etapa 11): una imagen IMPORTADA al proyecto (`{kind: image, media_id}`) o un
    sticker de las plantillas incluidas (`{kind: sticker, template}`), con una posición opcional. None = sin adjunto."""
    if attachment is None:
        return None
    if not isinstance(attachment, dict) or attachment.get("kind") not in ATTACHMENT_KINDS:
        raise fail("bad_argument", "El adjunto del comentario debe ser una imagen o un sticker.")
    position = attachment.get("position")
    if position is not None and position not in POSITIONS:
        raise fail("bad_argument", "Posición del adjunto no válida.")
    if attachment["kind"] == "image":
        media_id = attachment.get("media_id")
        media = next((m for m in doc.get("media") or [] if m["id"] == media_id), None)
        if media is None:
            raise fail("unknown_media", "La imagen adjunta no está en el proyecto: impórtala primero.", str(media_id))
        if media.get("kind") != "image":
            raise fail("bad_argument", "El adjunto debe ser una imagen (PNG, JPG, WebP…), no un vídeo ni un audio.")
        out = {"kind": "image", "media_id": media_id}
    else:
        template = attachment.get("template")
        if not isinstance(template, str) or not template.startswith(STICKER_PREFIXES):
            raise fail("bad_argument", "Ese sticker no existe.")
        out = {"kind": "sticker", "template": template}
    if position is not None:
        out["position"] = position
    return out


def _duration(value) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise fail("bad_argument", "La duración del comentario no puede ser negativa.")
    return value


def add_comment(
    doc: dict, version: int, text: str, type_: str, timeline_time: int, anchor: dict | None = None, duration: int = 0,
    attachment: dict | None = None,
) -> EditResult:  # fmt: skip
    text = (text or "").strip()
    attachment = check_attachment(doc, attachment)
    if not text and attachment:
        # Solo el adjunto («pon esto aquí»): el texto dice qué es, para leerlo en la lista y en la línea de tiempo.
        text = "Poner esta imagen aquí" if attachment["kind"] == "image" else "Poner este sticker aquí"
    if not text:
        raise fail("comment_empty", "El comentario no puede estar vacío.")
    if type_ not in COMMENT_TYPES:
        raise fail("bad_argument", "Tipo de comentario no válido.")
    if timeline_time < 0:
        raise fail("bad_argument", "La marca de tiempo no puede ser negativa.")
    comment = {
        "id": uuid.uuid4().hex[:12],
        "text": text,
        "type": type_,
        "status": "pending",
        "result": None,
        "created_at": _now(),
        "project_version": version,
        "author": "user",
        "timeline_time": timeline_time,
        "anchor": anchor if anchor is not None else _anchor(doc, timeline_time),
    }
    if _duration(duration):
        comment["duration"] = duration  # un tramo («de aquí a aquí»); sin duración es un punto
    if attachment:
        comment["attachment"] = attachment
    if "comments" in doc:
        patch = [{"op": "add", "path": "/comments/-", "value": comment}]
    else:
        patch = [{"op": "add", "path": "/comments", "value": [comment]}]
    return EditResult(f"Comentario: {_short(text)}", patch, {"comment_id": comment["id"]})


def add_comment_on_media(doc: dict, version: int, text: str, type_: str, media_id: str, source_time: int) -> EditResult:
    """Nota (idea) sobre un instante del medio ORIGINAL, sin que haga falta tenerlo en la línea de tiempo: se ancla al
    medio y, cuando esa parte se añada al montaje (por ejemplo desde una sección), aparece en su sitio y se puede
    interpretar como cualquier comentario. Mientras tanto queda «sin colocar» (última posición 0)."""
    media = next((m for m in doc["media"] if m["id"] == media_id), None)
    if media is None:
        raise fail("unknown_media", "Ese medio no está en el proyecto.", media_id)
    if source_time < 0 or source_time > (media.get("duration") or 0):
        raise fail("bad_argument", "El instante no cae dentro del medio.")
    found = locate_source(doc, media_id, source_time)
    timeline_time = min((t for _c, t in found), default=0)
    return add_comment(
        doc, version, text, type_, timeline_time,
        anchor={"media_id": media_id, "clip_id": None, "source_time": source_time},
    )  # fmt: skip


def _index(doc: dict, comment_id: str) -> int:
    for i, c in enumerate(doc.get("comments", [])):
        if c["id"] == comment_id:
            return i
    raise fail("unknown_comment", "Ese comentario no existe.", comment_id)


def update_comment(doc: dict, comment_id: str, **changes) -> EditResult:
    i = _index(doc, comment_id)
    new = dict(doc["comments"][i])
    labels = []
    if "status" in changes:
        if changes["status"] not in COMMENT_STATUSES:
            raise fail("bad_argument", "Estado de comentario no válido.")
        new["status"] = changes["status"]
        labels.append(
            {"pending": "pendiente", "processed": "procesado", "accepted": "aceptado", "rejected": "rechazado"}[
                new["status"]
            ]
        )
    if "result" in changes:
        new["result"] = changes["result"] or None
        labels.append("resultado")
    if "text" in changes:
        text = (changes["text"] or "").strip()
        if not text:
            raise fail("comment_empty", "El comentario no puede estar vacío.")
        new["text"] = text
        labels.append("texto")
    if "type" in changes:
        if changes["type"] not in COMMENT_TYPES:
            raise fail("bad_argument", "Tipo de comentario no válido.")
        new["type"] = changes["type"]
        labels.append("tipo")
    if "time" in changes and "source_time" in changes:
        raise fail("bad_argument", "Mueve el comentario en la línea de tiempo o en el medio original, no las dos cosas.")
    if "source_time" in changes:
        # Mover una nota a otro instante del MEDIO ORIGINAL (etapa 4 del plan A–H): cambia solo su anclaje. Su id, texto,
        # tipo, estado y su `timeline_time` guardado no cambian; dónde se ve en el montaje sale del anclaje, como siempre.
        anchor = new.get("anchor") or {}
        media = next((m for m in doc.get("media") or [] if m["id"] == anchor.get("media_id")), None)
        if media is None:
            raise fail("no_anchor", "Este comentario no está anclado a un medio original.")
        source_time = changes["source_time"]
        if not isinstance(source_time, int) or isinstance(source_time, bool):
            raise fail("bad_argument", "El instante debe ser un número entero de flicks.")
        if source_time < 0 or source_time > (media.get("duration") or 0):
            raise fail("bad_argument", "El instante no cae dentro del medio.")
        new["anchor"] = {**anchor, "source_time": source_time, "clip_id": None}
        labels.append("instante del original")
    if "time" in changes:
        # Mover el comentario: se vuelve a anclar al contenido que hay en el nuevo instante, como al crearlo.
        time = changes["time"]
        if not isinstance(time, int) or isinstance(time, bool) or time < 0:
            raise fail("bad_argument", "La marca de tiempo no puede ser negativa.")
        new["timeline_time"] = time
        new["anchor"] = _anchor(doc, time)
        labels.append("posición")
    if "duration" in changes:
        if _duration(changes["duration"]):
            new["duration"] = changes["duration"]
        else:
            new.pop("duration", None)
        labels.append("duración")
    if "attachment" in changes:
        attachment = check_attachment(doc, changes["attachment"])
        if attachment:
            new["attachment"] = attachment
        else:
            new.pop("attachment", None)
        labels.append("adjunto")
    if new == doc["comments"][i]:
        raise fail("no_change", "El comentario no cambia.")
    return EditResult(
        f"Comentario {', '.join(labels)}: {_short(new['text'])}",
        [{"op": "replace", "path": f"/comments/{i}", "value": new}],
    )


def delete_comment(doc: dict, comment_id: str) -> EditResult:
    i = _index(doc, comment_id)
    return EditResult(
        f"Eliminar comentario: {_short(doc['comments'][i]['text'])}", [{"op": "remove", "path": f"/comments/{i}"}]
    )


def resolve_time(doc: dict, comment: dict) -> tuple[int, bool]:
    """Posición actual del comentario en la línea de tiempo y si quedó huérfano (su sección ya no está)."""
    anchor = comment.get("anchor")
    if anchor:
        found = locate_source(doc, anchor["media_id"], anchor["source_time"])
        if found:
            same = [t for clip, t in found if clip["id"] == anchor.get("clip_id")]
            if same:
                return same[0], False
            nearest = min(found, key=lambda ct: abs(ct[1] - comment["timeline_time"]))
            return nearest[1], False
        return comment["timeline_time"], True
    return comment["timeline_time"], False


def listing(doc: dict) -> list[dict]:
    """Comentarios ordenados por su posición actual, con la posición resuelta y la marca de huérfano."""
    out = []
    for c in doc.get("comments", []):
        t, orphaned = resolve_time(doc, c)
        out.append({**c, "time": t, "end": t + c.get("duration", 0), "orphaned": orphaned})
    return sorted(out, key=lambda c: (c["time"], c["created_at"]))
