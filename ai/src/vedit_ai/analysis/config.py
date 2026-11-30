"""Configuración del análisis: umbrales explícitos y tres niveles predefinidos."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace

PRESET_LABELS = {
    "conservative": "Conservador (solo lo evidente)",
    "balanced": "Equilibrado",
    "tight": "Ajustado (ritmo rápido, estilo creador)",
}

_PRESETS: dict[str, dict] = {
    "conservative": {
        "min_pause_s": 1.2,
        "keep_pause_s": 0.4,
        "sentence_keep_s": 0.6,
        "min_confidence": 0.5,
        "review_below": 0.7,
    },
    "balanced": {},
    "tight": {
        "min_pause_s": 0.5,
        "keep_pause_s": 0.2,
        "sentence_keep_s": 0.3,
        "min_confidence": 0.3,
        "review_below": 0.55,
    },
}


@dataclass(frozen=True)
class AnalysisConfig:
    preset: str = "balanced"
    pauses: bool = True
    fillers: bool = True
    repetitions: bool = True
    false_starts: bool = True
    use_llm: bool = True
    min_pause_s: float = 0.8  # pausas más cortas que esto no se tocan
    keep_pause_s: float = 0.3  # pausa que queda dentro de una frase
    sentence_keep_s: float = 0.45  # pausa que queda entre frases
    edge_keep_s: float = 0.25  # silencio que queda antes de la primera palabra
    tail_keep_s: float = 0.5  # silencio que queda tras la última palabra
    min_edge_s: float = 1.0  # silencio inicial/final a partir del cual se propone recortar
    noise_db: float = -35.0  # umbral de silencio del audio
    min_confidence: float = 0.35  # por debajo, no se propone
    review_below: float = 0.6  # por debajo, el cambio queda «para revisar»
    llm_max_items: int = 60  # máximo de casos dudosos que se consultan al modelo de lenguaje
    keep_fillers: tuple[str, ...] = ()  # muletillas que NO se proponen (p. ej. «este»): lo aprende la memoria

    @classmethod
    def from_dict(cls, data: dict | None) -> AnalysisConfig:
        """Aplica el nivel elegido y después los valores sueltos que se hayan indicado."""
        data = dict(data or {})
        preset = data.get("preset") or "balanced"
        if preset not in _PRESETS:
            raise ValueError(f"Nivel de análisis desconocido: {preset}")
        known = {f.name for f in fields(cls)}
        values = {**_PRESETS[preset], **{k: v for k, v in data.items() if k in known}, "preset": preset}
        if "keep_fillers" in values:
            values["keep_fillers"] = tuple(values["keep_fillers"] or ())
        return replace(cls(), **values)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["keep_fillers"] = list(self.keep_fillers)
        return data


def presets() -> list[dict]:
    return [{"id": k, "label": PRESET_LABELS[k], **AnalysisConfig.from_dict({"preset": k}).to_dict()} for k in _PRESETS]
