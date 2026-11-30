"""Genera los 10 perfiles de edición iniciales de config/editing-profiles/.

Son datos (JSON); este script solo los mantiene coherentes entre sí. Uso:  .\\.venv\\Scripts\\python.exe scripts\\gen_editing_profiles.py
"""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "config" / "editing-profiles"
CF = {"plugin": "builtin.transition.crossfade"}
HD, VERT, SQ = {"width": 1920, "height": 1080}, {"width": 1080, "height": 1920}, {"width": 1080, "height": 1080}


def profile(pid, name, description, tone, canvas, analysis, captions, audio, export, pacing, graphics, destructive):
    return {
        "schema_version": 1,
        "id": pid,
        "name": name,
        "description": description,
        "version": "1.0.0",
        "tone": tone,
        "canvas": canvas,
        "analysis": analysis,
        "captions": {"preset": captions},
        "audio": audio,
        "export": {"profile_id": export},
        "pacing": pacing,
        "graphics": graphics,
        "feedback": {"confirm_destructive_over_s": destructive},
    }


PROFILES = [
    profile(
        "entrevista",
        "Entrevista / podcast en video",
        "Conversación de una o dos personas: respeta los silencios con intención, subtítulos discretos y sonoridad de voz.",
        "Natural y pausado. Se conservan las pausas que dan énfasis; se quitan vacilaciones evidentes.",
        HD,
        {"preset": "conservative", "min_pause_s": 1.2, "keep_pause_s": 0.4},
        "clasico",
        {"loudness_lufs": -16, "duck_db": -16, "denoise_db": 10},
        "youtube-1080p",
        {"image_seconds": 5, "ken_burns": False, "transition": {**CF, "seconds": 0.4}},
        {"accent": "#1a73e8", "text_color": "#ffffff", "panel": "#101827", "font": "Montserrat"},
        3.0,
    ),
    profile(
        "tutorial",
        "Tutorial de software o producto",
        "Explicación paso a paso con voz en off o pantalla: ritmo medio, subtítulos claros y rótulos para los pasos.",
        "Claro y ordenado. Cada paso se entiende solo; las pausas largas se acortan.",
        HD,
        {"preset": "balanced"},
        "caja-oscura",
        {"loudness_lufs": -16, "duck_db": -18, "denoise_db": 8},
        "youtube-1080p",
        {"image_seconds": 5, "ken_burns": False, "transition": {**CF, "seconds": 0.3}},
        {"accent": "#16a34a", "text_color": "#ffffff", "panel": "#0f172a", "font": "Montserrat"},
        2.5,
    ),
    profile(
        "vlog",
        "Vlog personal",
        "Cámara en mano y energía variable: ritmo ágil, subtítulos que resaltan la palabra y música de fondo.",
        "Cercano y dinámico. Cortes rápidos, sin silencios muertos.",
        HD,
        {"preset": "tight", "min_pause_s": 0.6, "keep_pause_s": 0.2},
        "creador-resaltado",
        {"loudness_lufs": -14, "duck_db": -14, "denoise_db": 12},
        "youtube-1080p",
        {"image_seconds": 3, "ken_burns": True, "transition": {**CF, "seconds": 0.3}},
        {"accent": "#f97316", "text_color": "#ffffff", "panel": "#1f2937", "font": "Poppins"},
        2.0,
    ),
    profile(
        "reels",
        "Reels, Shorts y TikTok (vertical)",
        "Video corto vertical: ritmo muy rápido, subtítulos grandes palabra por palabra y sonoridad alta para móvil.",
        "Directo y rápido. El gancho en los primeros segundos; nada de relleno.",
        VERT,
        {"preset": "tight", "min_pause_s": 0.4, "keep_pause_s": 0.15},
        "palabra-por-palabra",
        {"loudness_lufs": -14, "duck_db": -14, "denoise_db": 12},
        "vertical-1080x1920",
        {"image_seconds": 2.5, "ken_burns": True, "transition": None},
        {"accent": "#ec4899", "text_color": "#ffffff", "panel": "#111827", "font": "Anton"},
        1.5,
    ),
    profile(
        "presentacion",
        "Presentación o webinar",
        "Diapositivas con orador: ritmo pausado, subtítulos sobrios y cifras destacadas.",
        "Profesional y sereno. Las cifras y los títulos se muestran con calma.",
        HD,
        {"preset": "conservative", "min_pause_s": 1.5, "keep_pause_s": 0.5},
        "minimalista",
        {"loudness_lufs": -16, "duck_db": -18, "denoise_db": 8},
        "youtube-1080p",
        {"image_seconds": 6, "ken_burns": False, "transition": {**CF, "seconds": 0.5}},
        {"accent": "#2563eb", "text_color": "#ffffff", "panel": "#0b1220", "font": "Open Sans"},
        3.0,
    ),
    profile(
        "gameplay",
        "Gameplay o reacción",
        "Captura de juego con comentarios en vivo: cortes rápidos, subtítulos que resaltan y mucho contraste.",
        "Enérgico y divertido. Se quitan los tiempos muertos del juego.",
        HD,
        {"preset": "tight", "min_pause_s": 0.5, "keep_pause_s": 0.2},
        "creador-resaltado",
        {"loudness_lufs": -14, "duck_db": -12, "denoise_db": 10},
        "youtube-1080p",
        {"image_seconds": 3, "ken_burns": False, "transition": None},
        {"accent": "#a855f7", "text_color": "#ffffff", "panel": "#0f0f1a", "font": "Bangers"},
        2.0,
    ),
    profile(
        "documental",
        "Documental o video narrado",
        "Narración sobre imágenes y música: ritmo lento, zoom suave en las imágenes y transiciones largas.",
        "Contemplativo. Las imágenes respiran; la narración manda.",
        HD,
        {"preset": "conservative", "min_pause_s": 1.5, "keep_pause_s": 0.6},
        "clasico",
        {"loudness_lufs": -18, "duck_db": -20, "denoise_db": 6},
        "youtube-1080p",
        {"image_seconds": 7, "ken_burns": True, "transition": {**CF, "seconds": 0.8}},
        {"accent": "#d4a017", "text_color": "#f8fafc", "panel": "#1c1917", "font": "Lato"},
        4.0,
    ),
    profile(
        "corporativo",
        "Corporativo o institucional",
        "Comunicación de empresa: limpio, sobrio, sin efectos llamativos y con sonoridad de televisión.",
        "Formal y pulcro. Sin adornos innecesarios.",
        HD,
        {"preset": "conservative", "min_pause_s": 1.2, "keep_pause_s": 0.4},
        "minimalista",
        {"loudness_lufs": -23, "duck_db": -18, "denoise_db": 10},
        "youtube-1080p",
        {"image_seconds": 5, "ken_burns": False, "transition": {**CF, "seconds": 0.5}},
        {"accent": "#0f766e", "text_color": "#ffffff", "panel": "#0f172a", "font": "Open Sans"},
        3.0,
    ),
    profile(
        "clase",
        "Clase o curso en línea",
        "Lección grabada: explicaciones largas, subtítulos legibles, pausas acortadas y resúmenes en tarjetas.",
        "Didáctico y paciente. Cada idea con su tiempo.",
        HD,
        {"preset": "balanced", "min_pause_s": 1.0},
        "caja-oscura",
        {"loudness_lufs": -16, "duck_db": -18, "denoise_db": 10},
        "youtube-1080p",
        {"image_seconds": 6, "ken_burns": False, "transition": {**CF, "seconds": 0.4}},
        {"accent": "#0284c7", "text_color": "#ffffff", "panel": "#0c1a2b", "font": "Lato"},
        3.0,
    ),
    profile(
        "noticias",
        "Noticias o resumen",
        "Pieza informativa corta: ritmo vivo, rótulos con nombres y cifras, formato cuadrado para redes.",
        "Informativo y ágil. Datos primero.",
        SQ,
        {"preset": "balanced", "min_pause_s": 0.7, "keep_pause_s": 0.25},
        "caja-oscura",
        {"loudness_lufs": -16, "duck_db": -16, "denoise_db": 8},
        "square-1080",
        {"image_seconds": 4, "ken_burns": True, "transition": {**CF, "seconds": 0.3}},
        {"accent": "#dc2626", "text_color": "#ffffff", "panel": "#111111", "font": "Roboto"},
        2.0,
    ),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for p in PROFILES:
        (OUT / f"{p['id']}.json").write_text(json.dumps(p, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(PROFILES)} perfiles en {OUT}")


if __name__ == "__main__":
    main()
