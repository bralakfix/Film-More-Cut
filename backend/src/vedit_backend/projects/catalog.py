"""Catálogo de proyectos locales para la pantalla de inicio.

Lee cada `.vedit` en solo lectura (nunca lo abre como proyecto ni lo migra) y resume lo que la pantalla de inicio muestra:
nombre, resolución, fps, duración del montaje, medios y si falta alguno. El resultado se guarda por fecha y tamaño del
archivo y de su `-wal` (los cambios recientes viven ahí hasta que SQLite los pasa al archivo principal), así que
actualizar el catálogo solo vuelve a leer los proyectos que cambiaron.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from vedit_core.timebase import FLICKS_PER_SECOND

VISUAL_TRACKS = ("video", "graphics")


def _wal(path: Path) -> os.stat_result | None:
    """El `-wal` solo cuenta si tiene datos. Al leer en solo lectura, SQLite puede crearlo vacío o tocar su fecha (y la
    del `-shm`) sin cambiar nada del proyecto; tomar esa fecha diría «modificado hace un momento» sin serlo."""
    wal = path.with_name(path.name + "-wal")
    try:
        st = wal.stat()
    except OSError:
        return None
    return st if st.st_size > 0 else None


def _stamp(path: Path) -> tuple:
    st, w = path.stat(), _wal(path)
    return (st.st_mtime_ns, st.st_size, w.st_mtime_ns if w else 0, w.st_size if w else 0)


def read_document(path: Path) -> dict:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        row = conn.execute("SELECT json FROM document WHERE id=1").fetchone()
    finally:
        conn.close()
    if row is None:
        raise ValueError("sin documento")
    return json.loads(row[0])


def summarize(doc: dict) -> tuple[dict, dict | None]:
    """Resumen del documento y el medio de su miniatura (el del primer clip visual), tolerante con formatos antiguos."""
    s = doc.get("settings") or {}
    fps = s.get("fps") or None
    tracks = (doc.get("timeline") or {}).get("tracks") or []
    clips = [c for t in tracks for c in t.get("clips") or []]
    end = max((c.get("timeline_start", 0) + c.get("duration", 0) for c in clips), default=0)
    media = doc.get("media") or []
    by_id = {m.get("id"): m for m in media}
    missing = sum(1 for m in media if m.get("origin", "user") == "user" and not Path(m.get("path") or "").is_file())
    visual = sorted(
        (c for t in tracks if t.get("kind") in VISUAL_TRACKS for c in t.get("clips") or [] if c.get("media_id") in by_id),
        key=lambda c: c.get("timeline_start", 0),
    )
    thumb = next((by_id[c["media_id"]] for c in visual if by_id[c["media_id"]].get("kind") in ("video", "image")), None)
    summary = {
        "name": doc.get("name") or "Sin nombre",
        "width": s.get("width"),
        "height": s.get("height"),
        "fps": {"num": fps["num"], "den": fps["den"]} if isinstance(fps, dict) else None,
        "duration_s": round(end / FLICKS_PER_SECOND, 3),
        "media_count": len(media),
        "clip_count": len(clips),
        "missing_media": missing,
        "state": "missing_media" if missing else "ok",
    }
    return summary, thumb


class ProjectCatalog:
    def __init__(self) -> None:
        self._cache: dict[str, tuple[tuple, dict, dict | None]] = {}

    def describe(self, path: Path) -> tuple[dict, dict | None]:
        """(resumen, medio de la miniatura). Un archivo que falta o no se puede leer da un estado, no un error."""
        key = str(path)
        base = {"path": key}
        try:
            stamp = _stamp(path)
        except OSError:
            return {**base, "name": path.stem, "state": "missing"}, None
        hit = self._cache.get(key)
        if hit and hit[0] == stamp:
            return hit[1], hit[2]
        st, wal = path.stat(), _wal(path)
        modified = max(st.st_mtime, wal.st_mtime if wal else 0)  # la última edición puede estar aún solo en el -wal
        base |= {"modified_at": datetime.fromtimestamp(modified, UTC).isoformat(), "size_bytes": st.st_size}
        try:
            summary, thumb = summarize(read_document(path))
        except (sqlite3.Error, ValueError, KeyError, TypeError, AttributeError):
            summary, thumb = {"name": path.stem, "state": "damaged"}, None
        info = {**base, **summary}
        self._cache[key] = (stamp, info, thumb)
        return info, thumb
