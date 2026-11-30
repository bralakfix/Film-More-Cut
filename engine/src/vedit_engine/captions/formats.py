"""Formatos de subtítulos: SRT, WebVTT y ASS (con estilos), más lectores para comprobar la ida y vuelta.

Todos parten de los subtítulos YA proyectados sobre el montaje, así que los archivos coinciden con el video final.
"""

from __future__ import annotations

import re

from vedit_core import timebase as tb

from .model import F
from .style import fit_style, font_px, normalize_style, render_lines, wrap_lines

# Código ISO 639-2 para el idioma de una pista mov_text.
ISO_639_2 = {"es": "spa", "en": "eng", "pt": "por", "fr": "fra", "de": "deu", "it": "ita", "ca": "cat", "ja": "jpn"}


def iso_639_2(language: str | None) -> str:
    return ISO_639_2.get((language or "").lower()[:2], "und")


def _ms(flicks: int) -> int:
    return max(0, round(flicks * 1000 / F))


def _clock(ms: int, sep: str) -> str:
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{milli:03d}"


def speaker_prefix(cue: dict, style: dict) -> str:
    """«Nombre: » si el estilo pide mostrar el hablante y el subtítulo tiene uno."""
    return f"{cue['speaker']}: " if style.get("speaker_names") and cue.get("speaker") else ""


def cue_lines(cue: dict, style: dict) -> list[str]:
    return wrap_lines(speaker_prefix(cue, style) + cue["text"], style["max_chars"], style["max_lines"])


def to_srt(cues: list[dict], style: dict | None = None) -> str:
    style = normalize_style(style)
    blocks = []
    for i, cue in enumerate(cues, 1):
        a, b = _ms(cue["start"]), max(_ms(cue["end"]), _ms(cue["start"]) + 1)
        blocks.append(f"{i}\n{_clock(a, ',')} --> {_clock(b, ',')}\n" + "\n".join(cue_lines(cue, style)))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def to_vtt(cues: list[dict], style: dict | None = None) -> str:
    style = normalize_style(style)
    blocks = ["WEBVTT"]
    for cue in cues:
        a, b = _ms(cue["start"]), max(_ms(cue["end"]), _ms(cue["start"]) + 1)
        text = "\n".join(cue_lines(cue, style)).replace("&", "&amp;").replace("<", "&lt;")
        if cue.get("speaker"):  # etiqueta de voz de WebVTT: los reproductores pueden mostrarla o darle estilo
            name = cue["speaker"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            text = f"<v {name}>{text}"
        blocks.append(f"{_clock(a, '.')} --> {_clock(b, '.')}\n{text}")
    return "\n\n".join(blocks) + "\n"


# ---- ASS ----------------------------------------------------------------------------------------------


def _ass_color(hex_color: str, alpha: float = 1.0) -> str:
    """#RRGGBB → &HAABBGGRR (en ASS, alfa 00 es opaco y FF transparente)."""
    r, g, b = hex_color[1:3], hex_color[3:5], hex_color[5:7]
    return f"&H{round((1 - alpha) * 255):02X}{b}{g}{r}".upper()


def _ass_time(flicks: int) -> str:
    cs = max(0, round(flicks * 100 / F))
    h, rem = divmod(cs, 360_000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def ass_header(style: dict, width: int, height: int) -> str:
    size = round(font_px(style, width, height))
    outline = round(size * style["outline"], 1)
    shadow = round(size * style["shadow"], 1)
    align = {"bottom": 2, "middle": 5, "top": 8, "custom": 2}[style["position"]]
    mv, mh = round(height * style["margin_v"] / 100), round(width * style["margin_h"] / 100)
    if style["box"]:
        border, outline_col, back_col = (
            3,
            _ass_color(style["box_color"], style["box_opacity"]),
            _ass_color("#000000", 0),
        )
        outline = round(size * 0.22, 1)  # en BorderStyle 3 el contorno es el relleno de la caja
        shadow = 0
    else:
        border, outline_col, back_col = 1, _ass_color(style["outline_color"]), _ass_color(style["shadow_color"], 0.7)
    primary, secondary = _ass_color(style["color"]), _ass_color(style["highlight_color"])
    return (
        # WrapStyle 0: las líneas ya van partidas para que quepan; si aun así una no cupiera (letras muy anchas),
        # libass la parte en vez de dejarla cortada por los bordes del vídeo.
        "[Script Info]\nScriptType: v4.00+\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
        f"PlayResX: {width}\nPlayResY: {height}\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{style['font']},{size},{primary},{secondary},{outline_col},{back_col},"
        f"{-1 if style['bold'] else 0},{-1 if style['italic'] else 0},0,0,100,100,0,0,{border},{outline},{shadow},{align},"
        f"{mh},{mh},{mv},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def _anim(style: dict, first: bool, dur_ms: int) -> str:
    tags = ""
    if first and style["animation_in"] == "pop":
        tags += "\\fscx85\\fscy85\\t(0,140,\\fscx100\\fscy100)"
    fade_in = 120 if first and style["animation_in"] == "fade" else 0
    fade_out = 120 if style["animation_out"] == "fade" else 0
    if fade_in or fade_out:
        tags += f"\\fad({fade_in},{min(fade_out, max(dur_ms // 2, 0))})"
    return "{" + tags + "}" if tags else ""


def _render_words(
    words: list[dict], active: int | None, style: dict, lines: list[int], color: str | None = None
) -> str:
    """Texto ASS de las palabras con color de resalte (activa o enfatizada) y saltos de línea en `lines` (índices).
    `color` sustituye al color del texto (el del hablante)."""
    out = []
    hl = "&H" + _ass_color(style["highlight_color"])[4:] + "&"
    base = "&H" + _ass_color(color or style["color"])[4:] + "&"
    if color:
        out.append("{\\1c" + base + "}")
    scale = round(style["highlight_scale"] * 100)
    for i, w in enumerate(words):
        text = _esc(w["text"].upper() if style["uppercase"] else w["text"])
        if i == active:
            text = (
                "{\\1c"
                + hl
                + (f"\\fscx{scale}\\fscy{scale}" if scale != 100 else "")
                + "}"
                + text
                + "{\\1c"
                + base
                + ("\\fscx100\\fscy100" if scale != 100 else "")
                + "}"
            )
        elif w.get("emphasis"):
            text = "{\\1c" + hl + "}" + text + "{\\1c" + base + "}"
        out.append(text)
        if i + 1 < len(words):
            out.append("\\N" if i in lines else " ")
    return "".join(out)


def _line_breaks(words: list[dict], style: dict) -> list[int]:
    """Índices de palabra tras los que va un salto de línea, según el reparto equilibrado de wrap_lines. Un subtítulo
    que no cabe en `max_lines` líneas (p. ej. hecho para horizontal y visto en vertical) usa más líneas antes que
    salirse del vídeo; la pestaña Calidad lo marca como demasiado largo y «Corregir» lo divide."""
    lines = render_lines(" ".join(w["text"] for w in words), style["max_chars"], style["max_lines"])
    breaks, count = [], 0
    for line in lines[:-1]:
        count += len(line.split())
        breaks.append(count - 1)
    return breaks


def to_ass(cues: list[dict], style: dict | None, width: int, height: int) -> str:
    style = fit_style(normalize_style(style), width, height)
    out = [ass_header(style, width, height)]
    # Posición libre: cada línea anclada por su centro inferior en ese punto (como en el visor al arrastrarla).
    pos = (
        f"{{\\pos({round(style['pos_x'] * width)},{round(style['pos_y'] * height)})}}"
        if style["position"] == "custom"
        else ""
    )
    for cue in cues:
        words = cue["words"]
        start, end = cue["start"], max(cue["end"], cue["start"] + F // 100)
        dur_ms = _ms(end - start)
        color = cue.get("speaker_color")
        mode = style["mode"]
        # El nombre va como una «palabra» más delante, para que cuente al partir las líneas (no en el modo palabra).
        name = speaker_prefix(cue, style).strip()
        lead = [{"text": name, "start": start, "end": start}] if name and mode != "word" else []
        shown = lead + words
        brk = _line_breaks(shown, style)
        if mode == "conventional":
            events = [(start, end, _anim(style, True, dur_ms) + _render_words(shown, None, style, brk, color))]
        elif mode == "highlight":
            events = []
            for i, w in enumerate(words):
                a = start if i == 0 else w["start"]
                b = end if i + 1 == len(words) else max(words[i + 1]["start"], a + F // 100)
                text = _render_words(shown, i + len(lead), style, brk, color)
                events.append((a, b, _anim(style, i == 0, dur_ms) + text))
        else:  # word: una palabra cada vez
            events = []
            for i, w in enumerate(words):
                a = start if i == 0 else w["start"]
                b = end if i + 1 == len(words) else max(words[i + 1]["start"], a + F // 100)
                # Una palabra cada vez, en el color principal (solo las enfatizadas usan el color de resalte).
                events.append((a, b, _anim(style, True, _ms(b - a)) + _render_words([w], None, style, [], color)))
        for a, b, text in events:
            out.append(f"Dialogue: 0,{_ass_time(a)},{_ass_time(b)},Default,,0,0,0,,{pos}{text}\n")
    return "".join(out)


# ---- Lectores (para pruebas de ida y vuelta y para importar) -------------------------------------------

_TIME = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})")


def _parse_clock(s: str) -> int:
    m = _TIME.search(s)
    if not m:
        raise ValueError(f"Tiempo no válido: {s!r}")
    h, mi, se, ms = (int(x) for x in m.groups())
    return ((h * 60 + mi) * 60 + se) * 1000 + ms


def parse_srt(text: str) -> list[dict]:
    cues = []
    for block in re.split(r"\n\s*\n", text.strip().replace("\r\n", "\n")):
        lines = block.split("\n")
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        a, b = lines[1].split("-->")
        cues.append({"start_ms": _parse_clock(a), "end_ms": _parse_clock(b), "text": "\n".join(lines[2:])})
    return cues


def parse_vtt(text: str) -> list[dict]:
    cues = []
    for block in re.split(r"\n\s*\n", text.strip().replace("\r\n", "\n")):
        lines = [ln for ln in block.split("\n")]
        idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if idx is None:
            continue
        a, b = lines[idx].split("-->")
        body = "\n".join(lines[idx + 1 :]).replace("&lt;", "<").replace("&amp;", "&")
        cues.append({"start_ms": _parse_clock(a), "end_ms": _parse_clock(b.split()[0]), "text": body})
    return cues


_ASS_T = re.compile(r"(\d+):(\d{2}):(\d{2})\.(\d{2})")


def parse_ass(text: str) -> list[dict]:
    cues = []
    for line in text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        fields = line[len("Dialogue:") :].split(",", 9)
        t0, t1 = _ASS_T.search(fields[1]), _ASS_T.search(fields[2])
        ms = [
            ((int(g[0]) * 60 + int(g[1])) * 60 + int(g[2])) * 1000 + int(g[3]) * 10 for g in (t0.groups(), t1.groups())
        ]
        clean = re.sub(r"\{[^}]*\}", "", fields[9]).replace("\\N", "\n")
        cues.append({"start_ms": ms[0], "end_ms": ms[1], "text": clean})
    return cues


def timeline_seconds(flicks: int) -> float:
    return tb.flicks_to_seconds(flicks)
