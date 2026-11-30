"""Catálogo cerrado de intenciones que un comentario puede tener, y la interpretación (qué se entendió y con qué seguridad).

Un comentario libre («baja la música aquí», «acorta esta pausa») se traduce a UNA intención de este catálogo con sus
parámetros. Después, código determinista las convierte en operaciones validadas de la línea de tiempo: ni las reglas ni el
modelo de lenguaje escriben operaciones sueltas, así que lo que se propone siempre está dentro de lo que el motor sabe hacer.
"""

from __future__ import annotations

from dataclasses import dataclass, field

INTENTS: dict[str, str] = {
    "remove_phrase": "Quitar una frase o unos segundos",
    "shorten_pause": "Acortar una pausa",
    "volume": "Cambiar el volumen",
    "denoise": "Reducir el ruido",
    "color": "Ajustar el color",
    "caption_text": "Corregir el texto de un subtítulo",
    "caption_speaker": "Cambiar quién habla en un subtítulo",
    "add_graphic": "Añadir un gráfico",
    "speed": "Cambiar la velocidad",
    "zoom": "Acercar la imagen",
    "fade": "Añadir un fundido",
    "split": "Dividir el clip",
    "transition": "Poner una transición",
    "none": "Solo una nota (sin cambios)",
}
COLOR_ADJUSTS = (
    "brighter", "darker", "more_contrast", "less_contrast", "more_saturation", "less_saturation", "warmer", "cooler",
)  # fmt: skip
TARGETS = ("voice", "music", "clip", "any")
# Ajustes de color por paso (suman al color actual del clip y se limitan al rango del motor).
COLOR_STEPS = {
    "brighter": ("exposure", 0.3), "darker": ("exposure", -0.3),
    "more_contrast": ("contrast", 15), "less_contrast": ("contrast", -15),
    "more_saturation": ("saturation", 20), "less_saturation": ("saturation", -20),
    "warmer": ("temperature", 15), "cooler": ("temperature", -15),
}  # fmt: skip
TRANSITIONS = {
    "crossfade": "builtin.transition.crossfade",
    "fadeblack": "builtin.transition.fadeblack",
    "fadewhite": "builtin.transition.fadewhite",
    "wipe": "builtin.transition.wipeleft",
    "slide": "builtin.transition.slideleft",
}
GRAPHICS = {
    "title": "builtin.graphics.title",
    "lower_third": "builtin.graphics.lower-third",
    "highlight": "builtin.graphics.highlight",
    "card": "builtin.graphics.card",
    "counter": "builtin.graphics.counter",
}


# Stickers incluidos que un comentario puede pedir por su nombre (etapa 11 del plan A–H). `positionable`: la plantilla
# admite x/y; las demás ocupan su sitio fijo (un marco, un visor REC…). Las coordenadas de POSITION_XY caben en el rango
# de x/y de todas las plantillas que las admiten (comprobado en sus plugin.json).
STICKERS: dict[str, dict] = {
    "star": {"template": "builtin.graphics.sticker-starburst", "label": "destello estelar", "positionable": True},
    "check": {"template": "builtin.graphics.sticker-check-alert", "label": "sello verificado", "positionable": True},
    "bubble": {"template": "builtin.graphics.sticker-speech-bubble", "label": "bocadillo de diálogo", "positionable": True},
    "new": {"template": "builtin.graphics.sticker-tag-new", "label": "etiqueta «Nuevo»", "positionable": True},
    "offer": {"template": "builtin.graphics.sticker-tag-offer", "label": "sello de oferta", "positionable": True},
    "arrow": {"template": "builtin.graphics.arrow", "label": "flecha", "positionable": True},
    "arrow_pulse": {"template": "builtin.graphics.sticker-arrow-pulse", "label": "flecha indicadora", "positionable": False},
    "frame": {"template": "builtin.graphics.sticker-neon-frame", "label": "marco luminoso", "positionable": False},
    "rec": {"template": "builtin.graphics.sticker-rec-hud", "label": "visor REC", "positionable": False},
}
STICKER_BY_TEMPLATE = {v["template"]: k for k, v in STICKERS.items()}
POSITION_XY: dict[str, tuple[float, float]] = {
    "top_left": (0.22, 0.22), "top": (0.5, 0.22), "top_right": (0.78, 0.22),
    "left": (0.22, 0.5), "center": (0.5, 0.5), "right": (0.78, 0.5),
    "bottom_left": (0.22, 0.78), "bottom": (0.5, 0.78), "bottom_right": (0.78, 0.78),
}  # fmt: skip
POSITION_LABELS = {
    "top_left": "arriba a la izquierda", "top": "arriba", "top_right": "arriba a la derecha",
    "left": "a la izquierda", "center": "en el centro", "right": "a la derecha",
    "bottom_left": "abajo a la izquierda", "bottom": "abajo", "bottom_right": "abajo a la derecha",
}  # fmt: skip
GRAPHIC_KINDS = ("text", "sticker", "image")


@dataclass
class Interpretation:
    intent: str
    confidence: float
    source: str  # "rules" | "llm"
    rationale: str = ""
    question: str = ""
    params: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "intent": self.intent, "label": INTENTS[self.intent], "confidence": round(self.confidence, 2),
            "source": self.source, "rationale": self.rationale, "question": self.question, "params": self.params,
        }  # fmt: skip
