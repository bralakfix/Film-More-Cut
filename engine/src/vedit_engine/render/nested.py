"""Exportación de clips compuestos (secuencias anidadas, Fase 11).

Cada secuencia que se usa se renderiza ANTES, con el mismo plan de la exportación, a un intermedio sin pérdida (FFV1 con
transparencia y audio PCM en MKV) del tamaño y los fps de la exportación. Después, cada clip compuesto pasa a ser un clip
normal de ese archivo: así su posición, escala, giro, opacidad, fundidos, modo de fusión, efectos, velocidad y
transiciones se aplican AL CONJUNTO, con el mismo código que cualquier vídeo. Lo que la secuencia no cubre queda
transparente (se ve lo de debajo).

Las secuencias de dentro se renderizan primero (de la más interna a la de fuera). Los intermedios se guardan en la caché
de exportación con una clave del contenido: si la secuencia no cambió, se reutilizan.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from vedit_core import timebase as tb

from ..cache import ContentCache
from ..media.probe import probe
from ..timeline.model import (
    TRACK_ACCEPTS,
    all_track_lists,
    media_by_id,
    sequence_refs,
    sequences_by_id,
    source_span,
    speed_of,
    tracks_end,
)
from .profiles import ExportSettings

MEDIA_PREFIX = "seq-"  # id del medio que sustituye a una secuencia en el documento aplanado
CACHE_KIND = "nested"
Progress = Callable[[float], None]


@dataclass(frozen=True)
class Nested:
    """Intermedio de una secuencia: archivo, duración (flicks) y si lleva sonido."""

    path: Path
    key: str
    duration: int
    has_audio: bool


def used_sequences(doc: dict) -> list[str]:
    """Secuencias que hacen falta para la línea de tiempo principal, de la más interna a la de fuera (cada una después
    de las que contiene)."""
    seqs = sequences_by_id(doc)
    order: list[str] = []

    def visit(tracks: list[dict]) -> None:
        for sid in sorted(sequence_refs(tracks)):
            if sid in seqs and sid not in order:
                visit(seqs[sid]["tracks"])
                order.append(sid)

    visit(doc["timeline"]["tracks"])
    return order


def needed_length(doc: dict, sequence_id: str, frame: int) -> int:
    """Lo que debe durar el intermedio: la secuencia entera o lo que pida el clip compuesto que más se alarga (un
    compuesto puede seguir más allá del final de su montaje; ahí se ve transparente)."""
    seq = sequences_by_id(doc)[sequence_id]
    longest = tracks_end(seq["tracks"])
    for tracks in all_track_lists(doc):
        for t in tracks:
            for c in t["clips"]:
                if c.get("sequence") == sequence_id:
                    longest = max(longest, c.get("source_in", 0) + max(source_span(c), frame))
    return max(longest, frame)


def sequence_document(doc: dict, sequence_id: str) -> dict:
    """La secuencia como un proyecto propio: sus pistas, los medios y ajustes del proyecto, sin subtítulos ni
    marcadores (son de la línea de tiempo principal)."""
    seq = sequences_by_id(doc)[sequence_id]
    out = {k: v for k, v in doc.items() if k not in ("captions", "timeline")}
    out["timeline"] = {"tracks": seq["tracks"]}
    return out


def flatten(doc: dict, rendered: dict[str, Nested], width: int, height: int) -> dict:
    """Copia del documento en la que cada clip compuesto usa el intermedio de su secuencia como medio."""
    out = copy.deepcopy(doc)
    for tracks in all_track_lists(out):
        for t in tracks:
            for c in t["clips"]:
                sid = c.pop("sequence", None)
                if sid is not None:
                    c["media_id"] = MEDIA_PREFIX + sid
    out["media"] = [*out["media"], *(_media_entry(sid, n, width, height) for sid, n in rendered.items())]
    out.pop("sequences", None)
    return out


def _media_entry(sequence_id: str, nested: Nested, width: int, height: int) -> dict:
    if nested.path.is_file():
        info = probe(nested.path)
    else:  # aún sin renderizar (comprobaciones antes de encolar): lo que tendrá el archivo
        info = {"kind": "video", "duration": nested.duration,
                "video": {"width": width, "height": height, "pix_fmt": "yuva420p", "color_space": "bt709",
                          "color_primaries": "bt709", "color_transfer": "bt709", "color_range": "tv"},
                "audio": {"channels": 2} if nested.has_audio else None}  # fmt: skip
    return {"id": MEDIA_PREFIX + sequence_id, "path": str(nested.path), "kind": "video", "fingerprint": nested.key,
            "duration": nested.duration, "probe": info, "origin": "derived"}  # fmt: skip


def intermediate_settings(settings: ExportSettings) -> ExportSettings:
    return ExportSettings(
        width=settings.width, height=settings.height, fps=settings.fps, encoder="ffv1", quality="high",
        fit=settings.fit, segments="off", container="nested", alpha=True, audio_channels=2,
    )  # fmt: skip


def _key(subdoc: dict, length: int, settings: ExportSettings) -> str:
    """Clave del intermedio: las pistas (con las claves de los intermedios de dentro), los medios que usan, la duración
    y lo que cambia la imagen o el sonido (tamaño, fps, ajuste y frecuencia)."""
    tracks = json.dumps(subdoc["timeline"]["tracks"], sort_keys=True)
    used = [m for m in subdoc["media"] if m["id"] in tracks]  # ids de 12 caracteres: no aparecen por casualidad
    payload = [
        tracks,
        [(m["id"], m.get("fingerprint"), m.get("path")) for m in used],
        subdoc["settings"].get("fps"),
        subdoc["settings"].get("sample_rate"),
        length,
        [settings.width, settings.height, str(settings.fps), settings.fit],
    ]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:32]


def plan_nested(
    doc: dict, settings: ExportSettings, cache: ContentCache
) -> tuple[dict, list[tuple[str, dict, Nested]]]:
    """Calcula, sin renderizar, el documento aplanado y la lista de intermedios (secuencia, su documento, intermedio)
    en el orden en que hay que hacerlos. Los que ya están en la caché no hace falta rehacerlos."""
    fps = settings.fps or Fraction(doc["settings"]["fps"]["num"], doc["settings"]["fps"]["den"])
    frame = round(tb.frame_duration(fps))
    rendered: dict[str, Nested] = {}
    steps: list[tuple[str, dict, Nested]] = []
    for sid in used_sequences(doc):
        sub = flatten(sequence_document(doc, sid), dict(rendered), settings.width, settings.height)
        length = needed_length(doc, sid, frame)
        key = _key(sub, length, settings)
        path = cache.path(CACHE_KIND, key, ".mkv")
        has_audio = _has_audio(sub)
        nested = Nested(path, key, length, has_audio)
        rendered[sid] = nested
        steps.append((sid, sub, nested))
    return flatten(doc, rendered, settings.width, settings.height), steps


def _has_audio(subdoc: dict) -> bool:
    """Si el intermedio llevará sonido: con el mismo criterio que la parte de audio de `build_plan` (pistas que suenan,
    clips con sonido que no están silenciados ni congelados)."""
    tracks = subdoc["timeline"]["tracks"]
    media = media_by_id(subdoc)
    any_solo = any(t.get("solo") for t in tracks)
    for t in tracks:
        if t.get("muted") or (any_solo and not t.get("solo")) or not TRACK_ACCEPTS.get(t["kind"]):
            continue
        for c in t["clips"]:
            m = media.get(c.get("media_id") or "")
            if not m or m["kind"] == "image" or not (m.get("probe") or {}).get("audio"):
                continue
            if not (c.get("params") or {}).get("mute_audio") and speed_of(c) != 0:
                return True
    return False


def render_nested(
    doc: dict,
    settings: ExportSettings,
    cache: ContentCache,
    temp_dir: Path,
    progress: Progress = lambda _f: None,
    on_process=lambda _p: None,
    scene_cache: Path | None = None,
    fonts_dir: Path | None = None,
) -> tuple[dict, dict]:
    """Renderiza los intermedios que falten y devuelve (documento aplanado, informe)."""
    from .plan import RenderPlan, build_plan  # plan importa este módulo
    from .runner import run_export

    _, steps = plan_nested(doc, settings, cache)
    isettings = intermediate_settings(settings)
    names = {sid: seq["name"] for sid, seq in sequences_by_id(doc).items()}
    warnings: list[str] = []
    todo: list[tuple[RenderPlan, Nested]] = []
    for sid, sub, nested in steps:  # el plan se calcula siempre (es barato): así sus avisos llegan aunque haya caché
        plan = build_plan(sub, isettings, fonts_dir=fonts_dir, duration_flicks=nested.duration)
        warnings += [f"En «{names[sid]}»: {w}" for w in plan.summary["warnings"]]
        if cache.get(CACHE_KIND, nested.key, ".mkv") is None:
            todo.append((plan, nested))
    temp_dir.mkdir(parents=True, exist_ok=True)
    for i, (plan, nested) in enumerate(todo):
        work = Path(tempfile.mkdtemp(prefix="nested-", dir=temp_dir))
        try:
            report = run_export(
                plan, work, temp_dir, nested.key,
                lambda f, i=i: progress((i + f) / len(todo)), on_process, scene_cache=scene_cache,
            )  # fmt: skip
            cache.commit(Path(report["path"]), CACHE_KIND, nested.key, ".mkv")
        finally:
            shutil.rmtree(work, ignore_errors=True)
    keep = {s[2].path for s in steps}
    cache.evict(protect=keep)
    # Las rutas ya existen: se vuelve a aplanar para leer los datos reales de cada archivo.
    flat, _ = plan_nested(doc, settings, cache)
    return flat, {"nested_sequences": len(steps), "nested_rendered": len(todo), "warnings": warnings}


__all__ = ["MEDIA_PREFIX", "Nested", "flatten", "plan_nested", "render_nested", "used_sequences"]
