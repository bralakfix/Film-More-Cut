"""Modelo de la línea de tiempo: convenciones, rejilla de fotogramas y errores.

Convenciones del documento:
- `timeline.tracks[0]` es la fila de arriba; en vídeo, las filas de arriba se componen encima.
- Todos los tiempos son enteros en flicks y caen sobre la rejilla de fotogramas del proyecto.
- Un clip de vídeo lleva el audio de su medio; `params.mute_audio` lo silencia. «Separar el audio» crea un clip del mismo
  medio en una pista de audio (que solo usa su sonido), silencia el del vídeo y los VINCULA (`link`).
- Clips vinculados (`link` igual): se mueven, recortan, dividen y eliminan juntos.
- `speed` es racional; la Fase 2 solo admite 1/1 (rampas y cambios de velocidad: Fase 5).
- Transformaciones (Fase 10), como en CSS con el origen en el punto de anclaje: cada punto p de la imagen ajustada al
  lienzo (relativo a su centro) va a  P + A + R(rotation)·scale·F(flip)·(p − A), con A = anclaje y P = (x, y). El recorte
  oculta bordes sin mover lo que queda (la imagen visible no cambia de sitio).
"""

from __future__ import annotations

from fractions import Fraction

from vedit_core import timebase as tb
from vedit_core.errors import VeditError

TRACK_LABELS = {"video": "Video", "audio": "Audio", "music": "Música", "voice": "Voz", "graphics": "Gráficos"}
EDITABLE_TRACK_KINDS = tuple(TRACK_LABELS)
# Medios admitidos por tipo de pista. caption/graphics se rellenan en fases posteriores.
TRACK_ACCEPTS = {
    "video": {"video", "image"},
    # Un vídeo en una pista de audio aporta solo su sonido (audio separado de su clip de vídeo).
    "audio": {"audio", "video"},
    "music": {"audio", "video"},
    "voice": {"audio", "video"},
    "graphics": set(),  # sus clips llevan una escena en vez de un medio
}
AUDIO_TRACK_KINDS = ("audio", "music", "voice")
# Parámetros de imagen: solo tienen sentido en pistas de vídeo o de gráficos.
VISUAL_PARAMS = (
    "opacity", "scale", "x", "y", "zoom", "focus_x", "focus_y", "rotation", "flip_h", "flip_v",
    "crop_left", "crop_top", "crop_right", "crop_bottom", "anchor_x", "anchor_y", "color", "effects", "mask", "blend_mode",
    "track_matte",
)  # fmt: skip
# Modos de fusión (Fase 11): nombre → (filtro `blend` de FFmpeg, `mix-blend-mode` de CSS). Solo los que tienen la misma
# fórmula en los dos, comprobado exportando: la capa de abajo va primero en `blend` (como el «fondo» de CSS), salvo en
# «burn», que FFmpeg define con los papeles al revés (BLEND_SWAPPED). Sin «luz suave»: FFmpeg y CSS usan fórmulas distintas.
BLEND_MODES: dict[str, tuple[str, str]] = {
    "multiply": ("multiply", "multiply"),
    "screen": ("screen", "screen"),
    "overlay": ("overlay", "overlay"),
    "darken": ("darken", "darken"),
    "lighten": ("lighten", "lighten"),
    "difference": ("difference", "difference"),
    "add": ("addition", "plus-lighter"),
    "hardlight": ("hardlight", "hard-light"),
    "dodge": ("dodge", "color-dodge"),
    "burn": ("burn", "color-burn"),
}
BLEND_SWAPPED = frozenset({"burn"})
CROP_PARAMS = ("crop_left", "crop_top", "crop_right", "crop_bottom")
MAX_CROP = 0.9  # lo recortado por cada eje (izquierda + derecha, arriba + abajo) deja al menos un 10 % visible
DEFAULT_IMAGE_SECONDS = 5

# Parámetros de clip conocidos: nombre -> (mínimo, máximo) o None para booleanos.
CLIP_PARAM_RANGES: dict[str, tuple[float, float] | None] = {
    "volume_db": (-60.0, 24.0),
    "mute_audio": None,
    "opacity": (0.0, 1.0),
    "scale": (0.05, 10.0),
    "x": (-2.0, 2.0),
    "y": (-2.0, 2.0),
    "zoom": (1.0, 10.0),  # ampliación del cuadro (se recorta una ventana del tamaño original)
    "focus_x": (0.0, 1.0),  # punto del cuadro (0–1) sobre el que se centra el zoom
    "focus_y": (0.0, 1.0),
    # Transformaciones (Fase 10). Rotación en grados, sentido horario; recorte en fracciones de la imagen; anclaje como
    # punto de la imagen (0–1) alrededor del que se gira y se escala.
    "rotation": (-360.0, 360.0),
    "flip_h": None,
    "flip_v": None,
    "crop_left": (0.0, MAX_CROP),
    "crop_top": (0.0, MAX_CROP),
    "crop_right": (0.0, MAX_CROP),
    "crop_bottom": (0.0, MAX_CROP),
    "anchor_x": (0.0, 1.0),
    "anchor_y": (0.0, 1.0),
    "fade_in": (0, 3600 * tb.FLICKS_PER_SECOND),
    "fade_out": (0, 3600 * tb.FLICKS_PER_SECOND),
    # Procesamiento de audio (M11). 0 en un filtro = apagado.
    "highpass_hz": (0, 600),
    "lowpass_hz": (0, 22000),
    "hum_hz": (0, 60),  # solo 0, 50 o 60 (se comprueba aparte)
    "hum_harmonics": (1, 6),
    "denoise_db": (0, 40),
    "denoise_floor_db": (-80.0, -20.0),  # ruido de fondo medido del clip (lo usa la reducción de ruido)
    "eq_low_db": (-12.0, 12.0),
    "eq_mid_db": (-12.0, 12.0),
    "eq_high_db": (-12.0, 12.0),
    "pan": (-1.0, 1.0),  # panorámica: −1 izquierda, 0 centro, 1 derecha
    "comp_ratio": (1.0, 20.0),
    "comp_threshold_db": (-60.0, 0.0),
    "comp_attack_ms": (1.0, 500.0),
    "comp_release_ms": (10.0, 2000.0),
    "comp_makeup_db": (0.0, 24.0),
}
# Valores sueltos permitidos además del rango (parámetros que no admiten cualquier número).
CLIP_PARAM_CHOICES: dict[str, tuple[float, ...]] = {"hum_hz": (0, 50, 60)}
CLIP_PARAM_MIN_NONZERO: dict[str, float] = {"highpass_hz": 20, "lowpass_hz": 1000}
TRACK_VOLUME_RANGE = (-60.0, 24.0)
MIN_SPEED, MAX_SPEED = Fraction(1, 4), Fraction(4)  # velocidad constante de un clip (0 = fotograma congelado)


class TimelineError(VeditError):
    pass


def fail(code: str, message: str, detail: str | None = None) -> TimelineError:
    return TimelineError(f"timeline.{code}", message, detail)


class Grid:
    """Rejilla de fotogramas del proyecto."""

    def __init__(self, rate: Fraction):
        self.rate = rate

    @classmethod
    def of(cls, doc: dict) -> Grid:
        fps = doc["settings"]["fps"]
        return cls(Fraction(fps["num"], fps["den"]))

    @property
    def frame(self) -> int:
        """Duración de un fotograma en flicks (entero)."""
        return round(tb.frame_duration(self.rate))

    def snap(self, flicks: int) -> int:
        return tb.snap_to_frame(flicks, self.rate)

    def floor(self, flicks: int) -> int:
        return tb.frames_to_flicks(tb.flicks_to_frames(flicks, self.rate), self.rate)


def clip_end(clip: dict) -> int:
    return clip["timeline_start"] + clip["duration"]


def speed_of(clip: dict) -> Fraction:
    """Velocidad del clip como fracción exacta (1 = normal, 0 = fotograma congelado)."""
    speed = clip.get("speed") or {"num": 1, "den": 1}
    return Fraction(speed["num"], speed["den"])


def source_span(clip: dict) -> int:
    """Duración que el clip consume del medio de origen (duración × velocidad)."""
    speed = clip.get("speed") or {"num": 1, "den": 1}
    return int(Fraction(clip["duration"]) * Fraction(speed["num"], speed["den"]))


def timeline_end(doc: dict) -> int:
    return max((clip_end(c) for t in doc["timeline"]["tracks"] for c in t["clips"]), default=0)


def media_by_id(doc: dict) -> dict[str, dict]:
    return {m["id"]: m for m in doc["media"]}


# ---- Secuencias anidadas (Fase 11, v4) ------------------------------------------------------------
# Una secuencia es un montaje con sus propias pistas (`doc.sequences`). Un clip compuesto es un clip de una pista de vídeo
# con `sequence` = id de la secuencia y sin medio: su imagen y su sonido son los de ese montaje, desde `source_in`.
MAX_NESTING = 4  # niveles de anidado admitidos (un compuesto dentro de otro, hasta 4)
# Lo que necesita un medio de origen (análisis, archivo derivado o cámaras): no vale en un clip compuesto.
SEQUENCE_CLIP_FORBIDDEN = ("stabilize", "multicam", "audio_from", "face_mosaic")


def sequences_by_id(doc: dict) -> dict[str, dict]:
    return {s["id"]: s for s in doc.get("sequences") or []}


def tracks_end(tracks: list[dict]) -> int:
    """Final del último clip de unas pistas (la duración de una secuencia)."""
    return max((clip_end(c) for t in tracks for c in t["clips"]), default=0)


def sequence_refs(tracks: list[dict]) -> set[str]:
    """Secuencias que usan directamente unas pistas (sus clips compuestos)."""
    return {c["sequence"] for t in tracks for c in t["clips"] if c.get("sequence")}


def all_track_lists(doc: dict) -> list[list[dict]]:
    """Las pistas de la línea de tiempo principal y las de cada secuencia."""
    return [doc["timeline"]["tracks"], *(s["tracks"] for s in doc.get("sequences") or [])]


def nesting_depth(doc: dict, tracks: list[dict], seen: tuple[str, ...] = ()) -> int:
    """Niveles de anidado por debajo de unas pistas (0 = sin clips compuestos). Lanza `timeline.nesting_cycle` si una
    secuencia acaba conteniéndose a sí misma."""
    seqs = sequences_by_id(doc)
    depth = 0
    for sid in sequence_refs(tracks):
        if sid in seen:
            raise fail("nesting_cycle", "Un clip compuesto no puede contenerse a sí mismo.", sid)
        if sid in seqs:
            depth = max(depth, 1 + nesting_depth(doc, seqs[sid]["tracks"], (*seen, sid)))
    return depth
