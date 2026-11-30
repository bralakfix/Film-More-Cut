"""Perfiles de idioma para la transcripción.

Whisper no tiene un modelo «de México»: el perfil es-MX fija el idioma español y añade una indicación inicial
(prompt) con puntuación y signos de apertura habituales en el español de México, que ayuda a que el modelo
mantenga acentos, «¿ ?» y «¡ !». No convierte la pronunciación ni el vocabulario regional.
"""

from __future__ import annotations

PROFILES: dict[str, dict] = {
    "es-MX": {
        "label": "Español (México)",
        "language": "es",
        "prompt": "Transcripción en español de México, con acentos y signos de puntuación. ¿Cómo estás? ¡Muy bien, gracias!",
    },
    # Para detectar muletillas: Whisper tiende a omitir «eh», «mmm» o «este»; este prompt le indica que los transcriba.
    "es-MX-literal": {
        "label": "Español (México), literal con muletillas",
        "language": "es",
        "prompt": "Transcripción literal, con muletillas y vacilaciones: Eh, este, o sea, pues, mmm. Bueno, eh... ¿no? Sí, este, la verdad es que, eh, no sé.",
    },
    "es": {"label": "Español", "language": "es", "prompt": None},
    "en": {"label": "Inglés", "language": "en", "prompt": None},
    "pt": {"label": "Portugués", "language": "pt", "prompt": None},
    "fr": {"label": "Francés", "language": "fr", "prompt": None},
    "de": {"label": "Alemán", "language": "de", "prompt": None},
    "it": {"label": "Italiano", "language": "it", "prompt": None},
    "auto": {"label": "Detectar automáticamente", "language": None, "prompt": None},
}
DEFAULT_PROFILE = "es-MX"


def resolve(profile: str | None, language: str | None = None, prompt: str | None = None) -> dict:
    """Idioma y prompt efectivos. Un código de idioma suelto (p. ej. «ja») se acepta tal cual."""
    key = profile or DEFAULT_PROFILE
    if key in PROFILES:
        base = PROFILES[key]
        return {"profile": key, "language": language or base["language"], "prompt": prompt or base["prompt"]}
    return {"profile": key, "language": key if len(key) in (2, 3) else None, "prompt": prompt}
