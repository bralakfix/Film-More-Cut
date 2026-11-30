"""Validación semántica del documento (lo que el JSON Schema no puede expresar).

Se ejecuta en cada operación: ninguna edición, venga del usuario, de la IA o de un comentario,
puede dejar el proyecto con solapes, medios inexistentes, rangos fuera del medio o parámetros inválidos.
"""

from __future__ import annotations

from vedit_core.errors import VeditError

from .. import automation, color
from .. import mosaic as mosaic_mod
from ..audio.filters import VOICE_FX, eq_bands_problem
from ..effects import apply as effects_apply
from ..effects import mask as mask_mod
from ..graphics import scene as scene_mod
from .model import (
    AUDIO_TRACK_KINDS,
    BLEND_MODES,
    CLIP_PARAM_CHOICES,
    CLIP_PARAM_MIN_NONZERO,
    CLIP_PARAM_RANGES,
    CROP_PARAMS,
    MAX_CROP,
    MAX_NESTING,
    MAX_SPEED,
    MIN_SPEED,
    SEQUENCE_CLIP_FORBIDDEN,
    TRACK_ACCEPTS,
    TRACK_VOLUME_RANGE,
    VISUAL_PARAMS,
    Grid,
    clip_end,
    fail,
    media_by_id,
    nesting_depth,
    source_span,
    speed_of,
)


def validate_params(params: dict) -> None:
    for key, value in params.items():
        if key == "color":
            color.validate(value)
            continue
        if key == "effects":
            effects_apply.check_structure(value)
            continue
        if key == "mask":
            mask_mod.validate(value)
            continue
        if key == "audio_from":  # audio limpio por modelo (medio derivado del propio medio del clip)
            if not isinstance(value, str) or not value:
                raise fail("bad_param", "«audio_from» debe ser el id de un medio.")
            continue
        if key == "stabilize":
            validate_stabilize(value)
            continue
        if key == "face_mosaic":
            mosaic_mod.validate(value)
            continue
        if key == "multicam":
            ok = (
                isinstance(value, dict)
                and set(value) == {"angles", "angle"}
                and isinstance(value["angles"], list)
                and 2 <= len(value["angles"]) <= 9
                and all(
                    isinstance(x, dict) and set(x) == {"media_id", "shift"} and isinstance(x["media_id"], str)
                    and isinstance(x["shift"], int) and not isinstance(x["shift"], bool)
                    for x in value["angles"]
                )
                and isinstance(value["angle"], int)
                and not isinstance(value["angle"], bool)
                and 0 <= value["angle"] < len(value["angles"])
            )  # fmt: skip
            if not ok:
                raise fail("bad_param", "«multicam» debe ser {angles: [{media_id, shift}] (2 a 9), angle}.")
            continue
        if key == "track_matte":  # máscara de pista: los clips de la pista de encima recortan este
            ok = (
                isinstance(value, dict)
                and set(value) <= {"mode", "invert"}
                and value.get("mode") in ("alpha", "luma")
                and isinstance(value.get("invert", False), bool)
            )
            if not ok:
                raise fail("bad_param", "«track_matte» debe ser {mode: alpha o luma, invert: sí o no}.")
            continue
        if key == "blend_mode":
            if value not in BLEND_MODES:
                raise fail("bad_param", f"Modo de fusión desconocido: «{value}».")
            continue
        if key == "voice_fx":
            if value not in VOICE_FX:
                raise fail("bad_param", f"Efecto de voz desconocido: «{value}».")
            continue
        if key == "eq_bands":
            problem = eq_bands_problem(value)
            if problem:
                raise fail("bad_param", problem)
            continue
        if key not in CLIP_PARAM_RANGES:
            raise fail("bad_param", f"Parámetro de clip desconocido: «{key}».")
        bounds = CLIP_PARAM_RANGES[key]
        if bounds is None:
            if not isinstance(value, bool):
                raise fail("bad_param", f"«{key}» debe ser sí o no.")
            continue
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise fail("bad_param", f"«{key}» debe ser un número.")
        if not bounds[0] <= value <= bounds[1]:
            raise fail("bad_param", f"«{key}» debe estar entre {bounds[0]:g} y {bounds[1]:g}.")
        if key in CLIP_PARAM_CHOICES and value not in CLIP_PARAM_CHOICES[key]:
            raise fail("bad_param", f"«{key}» solo admite {', '.join(f'{c:g}' for c in CLIP_PARAM_CHOICES[key])}.")
        if key in CLIP_PARAM_MIN_NONZERO and value and value < CLIP_PARAM_MIN_NONZERO[key]:
            raise fail("bad_param", f"«{key}» debe ser 0 (apagado) o al menos {CLIP_PARAM_MIN_NONZERO[key]:g}.")


STABILIZE_SMOOTHING = (1, 100)  # fotogramas a cada lado con los que se suaviza el movimiento de la cámara


def validate_stabilize(value: object) -> None:
    """{file: ruta del análisis .trf (junto al proyecto), from/to: tramo del medio analizado, smoothing}."""
    ok = (
        isinstance(value, dict)
        and set(value) == {"file", "from", "to", "smoothing"}
        and isinstance(value["file"], str)
        and value["file"]
        and all(isinstance(value[k], int) and not isinstance(value[k], bool) for k in ("from", "to", "smoothing"))
    )
    if not ok or not 0 <= value["from"] < value["to"]:
        raise fail("bad_param", "«stabilize» debe ser {file, from, to, smoothing}.")
    lo, hi = STABILIZE_SMOOTHING
    if not lo <= value["smoothing"] <= hi:
        raise fail("bad_param", f"La intensidad de la estabilización debe estar entre {lo} y {hi}.")


def validate_stabilized_clip(clip: dict, track_kind: str, media: dict) -> None:
    stab = (clip.get("params") or {}).get("stabilize")
    if not stab:
        return
    if track_kind != "video" or media.get("kind") != "video" or speed_of(clip) == 0:
        raise fail("bad_param", "Solo se puede estabilizar un clip de vídeo en movimiento.", clip["id"])
    if clip["source_in"] < stab["from"] or clip["source_in"] + source_span(clip) > stab["to"]:
        raise fail(
            "stabilize_range",
            "El clip ahora muestra una parte del vídeo que no se analizó: vuelve a estabilizarlo.",
            clip["id"],
        )


def validate_markers(doc: dict) -> None:
    ids: set[str] = set()
    for m in doc["timeline"].get("markers") or []:
        if m["id"] in ids:
            raise fail("duplicate_id", f"Marcador duplicado: {m['id']}")
        ids.add(m["id"])
        if m["time"] < 0:
            raise fail("bad_marker", "Un marcador no puede estar antes del inicio.", m["id"])


def validate_transform(clip: dict, track_kind: str) -> None:
    """Reglas de las transformaciones que dependen de varios parámetros o de la pista."""
    params, auto = clip.get("params") or {}, clip.get("automation") or {}
    if track_kind in AUDIO_TRACK_KINDS:
        visual = [k for k in VISUAL_PARAMS if k in params] + [k for k in auto if k in VISUAL_PARAMS]
        if visual:
            raise fail(
                "bad_param", "Un clip de una pista de audio no tiene imagen: no admite ajustes de imagen.", clip["id"]
            )
    for a, b, axis in (("crop_left", "crop_right", "horizontal"), ("crop_top", "crop_bottom", "vertical")):
        if params.get(a, 0) + params.get(b, 0) > MAX_CROP + 1e-9:
            raise fail(
                "bad_param", f"El recorte {axis} debe dejar visible al menos un {round((1 - MAX_CROP) * 100)} %.", clip["id"]
            )
    if any(params.get(k) for k in CROP_PARAMS) and (params.get("zoom", 1) != 1 or auto.get("zoom")):
        raise fail(
            "crop_zoom", "Un clip no puede tener a la vez recorte y zoom: los dos reencuadran la imagen.", clip["id"]
        )


def validate_captions(doc: dict) -> None:
    """Subtítulos: medio existente, ids únicos, palabras con tiempos coherentes y segmentos en orden."""
    media = media_by_id(doc)
    set_ids: set[str] = set()
    for cset in doc.get("captions") or []:
        if cset["id"] in set_ids:
            raise fail("duplicate_id", f"Conjunto de subtítulos duplicado: {cset['id']}")
        set_ids.add(cset["id"])
        if cset["media_id"] not in media:
            raise fail(
                "unknown_media", "Los subtítulos pertenecen a un medio que no está en el proyecto.", cset["media_id"]
            )
        names = [s["name"].strip().lower() for s in cset.get("speakers") or []]
        if len(names) != len(set(names)):
            raise fail("duplicate_id", "Dos hablantes de los subtítulos tienen el mismo nombre.")
        word_ids: set[str] = set()
        seg_ids: set[str] = set()
        previous_end = 0
        for seg in cset["segments"]:
            if seg["id"] in seg_ids:
                raise fail("duplicate_id", f"Subtítulo duplicado: {seg['id']}")
            seg_ids.add(seg["id"])
            for w in seg["words"]:
                if w["id"] in word_ids:
                    raise fail("duplicate_id", f"Palabra duplicada: {w['id']}")
                word_ids.add(w["id"])
                if w["end"] <= w["start"] or w["start"] < 0:
                    raise fail("caption_bad_timing", "Una palabra tiene tiempos no válidos.", w["id"])
                if w["start"] < previous_end - 1:
                    raise fail(
                        "caption_bad_timing", "Las palabras de los subtítulos deben estar en orden temporal.", w["id"]
                    )
                previous_end = w["end"]
            if "start" in seg and "end" in seg and seg["end"] <= seg["start"]:
                raise fail(
                    "caption_bad_timing", "La salida de un subtítulo debe ser posterior a su entrada.", seg["id"]
                )


# Lo que una transición no admite en los clips que une: la ventana de la transición se compone aparte, sobre el lienzo.
TRANSITION_BLOCKERS = ("fade_in", "fade_out", "mask", "stabilize")


def _plain_for_transition(clip: dict) -> bool:
    p, auto = clip.get("params") or {}, clip.get("automation") or {}
    if any(p.get(k) for k in TRANSITION_BLOCKERS) or p.get("opacity", 1) != 1 or p.get("x", 0) or p.get("y", 0):
        return False
    # La ventana de la transición se compone sobre el lienzo sin la posición del clip: rotar, voltear o recortar no cabe.
    if p.get("rotation", 0) or p.get("flip_h") or p.get("flip_v") or any(p.get(k) for k in CROP_PARAMS):
        return False
    return not any(auto.get(k) for k in ("opacity", "x", "y", "zoom", "focus_x", "focus_y", "rotation"))


def validate_transitions(track: dict, grid: Grid, media: dict) -> None:
    """Cada transición une dos clips contiguos de una pista de vídeo y cabe en ambos."""
    clips = sorted(track["clips"], key=lambda c: c["timeline_start"])
    for i, clip in enumerate(clips):
        spec = clip.get("transition")
        if not spec:
            continue
        where = clip["id"]
        if track["kind"] != "video":
            raise fail("bad_transition", "Solo se pueden poner transiciones entre clips de una pista de video.", where)
        if (
            not isinstance(spec, dict)
            or not isinstance(spec.get("plugin"), str)
            or not isinstance(spec.get("duration"), int)
        ):
            raise fail("bad_transition", "Una transición debe ser {plugin, duration, params}.", where)
        if spec["duration"] < 2 * grid.frame or grid.snap(spec["duration"]) != spec["duration"]:
            raise fail(
                "bad_transition", "La transición debe durar al menos dos fotogramas, ajustada a la rejilla.", where
            )
        if i == 0 or clip_end(clips[i - 1]) != clip["timeline_start"]:
            raise fail("bad_transition", "Una transición necesita un clip anterior pegado a este.", where)
        prev = clips[i - 1]
        half = (spec["duration"] // grid.frame) // 2 * grid.frame
        after = spec["duration"] - half
        before_prev = (prev.get("transition") or {}).get("duration", 0)
        prev_lead = before_prev - (before_prev // grid.frame // 2 * grid.frame) if before_prev else 0
        next_clip = clips[i + 1] if i + 1 < len(clips) else None
        next_spec = (next_clip or {}).get("transition")
        next_before = (next_spec["duration"] // grid.frame // 2 * grid.frame) if next_spec else 0
        if half + prev_lead > prev["duration"] or after + next_before > clip["duration"]:
            raise fail("bad_transition", "La transición es demasiado larga para los clips que une.", where)
        for c in (prev, clip):
            if not c.get("sequence") and media.get(c.get("media_id"), {}).get("kind") not in ("video", "image"):
                raise fail("bad_transition", "Una transición solo une clips de video o imagen.", where)
            if not _plain_for_transition(c):
                raise fail(
                    "transition_conflict",
                    "Un clip con transición no puede tener fundidos, máscara, estabilización, opacidad, posición, "
                    "rotación, volteo, recorte ni zoom animado.",
                    c["id"],
                )


def validate_graphic_clip(track: dict, clip: dict) -> None:
    if track["kind"] == "graphics":
        if clip.get("media_id"):
            raise fail("incompatible", "Un clip de gráficos no tiene medio de origen.", clip["id"])
        try:
            scene_mod.validate_scene(clip.get("scene"))
        except VeditError as exc:
            raise fail("bad_scene", exc.user_message, clip["id"]) from exc
        if speed_of(clip) != 1:
            raise fail("bad_speed", "Un clip de gráficos no tiene velocidad.", clip["id"])
    elif clip.get("scene") is not None:
        raise fail("incompatible", "Los gráficos solo van en pistas de gráficos.", clip["id"])


def validate_sequences(doc: dict) -> set[str]:
    """Secuencias: ids y nombres únicos, sin ciclos y con a lo sumo MAX_NESTING niveles. Devuelve sus ids."""
    ids: set[str] = set()
    names: set[str] = set()
    for seq in doc.get("sequences") or []:
        if seq["id"] in ids:
            raise fail("duplicate_id", f"Secuencia duplicada: {seq['id']}")
        ids.add(seq["id"])
        name = seq["name"].strip().casefold()
        if not name or name in names:
            raise fail("bad_sequence", f"Ya hay un clip compuesto con el nombre «{seq['name']}».")
        names.add(name)
    for seq in doc.get("sequences") or []:
        nesting_depth(doc, seq["tracks"], (seq["id"],))  # ciclos, también en secuencias que nadie usa
    if nesting_depth(doc, doc["timeline"]["tracks"]) > MAX_NESTING:
        raise fail("nesting_too_deep", f"Como mucho se pueden anidar {MAX_NESTING} niveles de clips compuestos.")
    return ids


def validate_sequence_clip(track: dict, clip: dict, sequence_ids: set[str]) -> None:
    """Un clip compuesto: en una pista de vídeo, sin medio, con una secuencia que existe y sin lo que pide un medio."""
    where = clip["id"]
    if track["kind"] != "video":
        raise fail("incompatible", "Un clip compuesto solo va en una pista de vídeo.", where)
    if clip.get("media_id") is not None or clip.get("scene") is not None:
        raise fail("incompatible", "Un clip compuesto no tiene medio ni escena propios.", where)
    if clip["sequence"] not in sequence_ids:
        raise fail("unknown_sequence", "El clip compuesto usa una secuencia que no está en el proyecto.", where)
    if clip.get("source_in", 0) < 0:
        raise fail("out_of_media", "El clip compuesto empieza antes que su secuencia.", where)
    params = clip.get("params") or {}
    if any(params.get(k) for k in SEQUENCE_CLIP_FORBIDDEN):
        raise fail(
            "incompatible",
            "Un clip compuesto no admite estabilización, multicámara, audio limpio ni mosaico de caras: aplícalos a los "
            "clips de dentro.",
            where,
        )


def validate_semantics(doc: dict) -> None:
    validate_captions(doc)
    validate_markers(doc)
    grid = Grid.of(doc)
    media = media_by_id(doc)
    folders = set(doc.get("media_folders") or [])
    for m in doc["media"]:
        if m.get("folder") is not None and m["folder"] not in folders:
            raise fail("unknown_folder", f"El medio está en una carpeta que no existe: «{m['folder']}».")
    sequence_ids = validate_sequences(doc)
    # Los ids de pistas y clips son únicos en todo el proyecto (también dentro de las secuencias): crear un compuesto
    # mueve los clips a la secuencia con su id, y deshacerlo los devuelve.
    track_ids: set[str] = set()
    clip_ids: set[str] = set()
    for tracks in [doc["timeline"]["tracks"], *(s["tracks"] for s in doc.get("sequences") or [])]:
        _validate_tracks(tracks, grid, media, sequence_ids, track_ids, clip_ids)


def _validate_tracks(
    tracks: list[dict], grid: Grid, media: dict, sequence_ids: set[str], track_ids: set[str], clip_ids: set[str]
) -> None:
    for track in tracks:
        if track["id"] in track_ids:
            raise fail("duplicate_id", f"Pista duplicada: {track['id']}")
        track_ids.add(track["id"])
        vol = track.get("volume_db", 0)
        if not TRACK_VOLUME_RANGE[0] <= vol <= TRACK_VOLUME_RANGE[1]:
            raise fail("bad_param", "El volumen de la pista está fuera de rango.")
        accepts = TRACK_ACCEPTS.get(track["kind"])

        previous_end = 0
        for clip in sorted(track["clips"], key=lambda c: c["timeline_start"]):
            if clip["id"] in clip_ids:
                raise fail("duplicate_id", f"Clip duplicado: {clip['id']}")
            clip_ids.add(clip["id"])
            if clip["duration"] <= 0:
                raise fail("bad_duration", "Un clip no puede tener duración cero.")
            if clip["timeline_start"] < previous_end:
                raise fail("overlap", "El clip se superpone con otro en la misma pista.", clip["id"])
            previous_end = clip_end(clip)
            if grid.snap(clip["timeline_start"]) != clip["timeline_start"]:
                raise fail("off_grid", "El clip no está alineado a un fotograma.", clip["id"])

            speed = speed_of(clip)
            if speed != 0 and not MIN_SPEED <= speed <= MAX_SPEED:
                raise fail("bad_speed", f"La velocidad debe estar entre {float(MIN_SPEED):g}× y {float(MAX_SPEED):g}×.")
            validate_params(clip.get("params") or {})
            if clip.get("automation"):
                automation.validate(clip["automation"], clip["duration"])
            validate_transform(clip, track["kind"])
            link = clip.get("link")
            if link is not None and (not isinstance(link, str) or not link):
                raise fail("bad_link", "El vínculo de un clip debe ser un identificador.", clip["id"])
            group = clip.get("group")
            if group is not None and (not isinstance(group, str) or not group):
                raise fail("bad_group", "El grupo de un clip debe ser un identificador.", clip["id"])

            if clip.get("sequence") is not None:
                validate_sequence_clip(track, clip, sequence_ids)
                continue
            validate_graphic_clip(track, clip)
            media_id = clip.get("media_id")
            if accepts is None or track["kind"] == "graphics":  # caption/graphics: sin medio de origen
                continue
            if media_id not in media:
                raise fail("unknown_media", "El clip usa un medio que no está en el proyecto.", str(media_id))
            m = media[media_id]
            if m["kind"] not in accepts:
                raise fail(
                    "incompatible",
                    f"Una pista de {track['kind']} no admite medios de tipo {m['kind']}.",
                    clip["id"],
                )
            if speed == 0 and m["kind"] != "video":
                raise fail("bad_speed", "Solo un vídeo puede tener un fotograma congelado.", clip["id"])
            clean = (clip.get("params") or {}).get("audio_from")
            if clean is not None and not (
                clean in media and media[clean]["kind"] == "audio" and media[clean].get("denoised_from") == media_id
            ):
                raise fail("bad_audio_from", "El audio limpio de este clip no corresponde a su medio.", clip["id"])
            validate_stabilized_clip(clip, track["kind"], m)
            if m["kind"] != "image":
                if clip["source_in"] < 0 or clip["source_in"] + source_span(clip) > m.get("duration", 0):
                    raise fail("out_of_media", "El clip se sale de la duración del medio.", clip["id"])
        validate_transitions(track, grid, media)
