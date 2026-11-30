"""Validación de calidad de los subtítulos del montaje (M06): temporización, legibilidad y área segura.

Solo informa. Las correcciones automáticas son una acción explícita (captions.autofix) y pueden ignorarse.
"""

from __future__ import annotations

from .model import F
from .style import TEXT_WIDTH_RATIO, UPPER_WIDTH_RATIO, fit_style, font_px, normalize_style, render_lines, wrap_lines

MAX_CPS = 20.0  # caracteres por segundo de lectura
MIN_DURATION_S = 0.8
EARLY_S = 0.35  # el subtítulo aparece antes de que se diga la primera palabra
LATE_S = 0.25  # aparece después de que ya se dijo
LINGER_S = 0.9  # se queda en pantalla tras la última palabra
MIN_SIZE_PCT = 3.5
LINE_HEIGHT_RATIO = 1.25


def _issue(code: str, severity: str, message: str, cue: dict | None = None, fixable: bool = False) -> dict:
    return {
        "id": f"{code}:{cue['id'] if cue else 'style'}",
        "code": code,
        "severity": severity,
        "message": message,
        "cue_id": cue["id"] if cue else None,
        "set_id": cue["set_id"] if cue else None,
        "segment_id": cue["segment_id"] if cue else None,
        "time": cue["start"] if cue else None,
        "fixable": fixable,
    }


def _secs(flicks: int) -> float:
    return flicks / F


def style_issues(style: dict, cues: list[dict], width: int, height: int) -> list[dict]:
    """Problemas del estilo respecto al lienzo: tamaño, contraste y área segura (se calcula con el subtítulo más largo)."""
    out: list[dict] = []
    style = fit_style(style, width, height)  # las líneas se miden como se dibujan: lo que cabe en este lienzo
    size_px = font_px(style, width, height)
    if style["size"] < MIN_SIZE_PCT:
        out.append(
            _issue(
                "small_text",
                "warning",
                f"El texto mide solo el {style['size']:g} % del lado corto del vídeo; puede ser difícil de leer en el "
                "teléfono.",
            )
        )
    if not style["box"] and style["outline"] == 0 and style["shadow"] == 0:
        out.append(
            _issue(
                "low_contrast", "warning", "Sin contorno, sombra ni caja: el texto puede perderse sobre fondos claros."
            )
        )
    if style["box"] and style["box_opacity"] < 0.3:
        out.append(_issue("low_contrast", "info", "La caja es muy transparente; el texto puede perder contraste."))
    if not cues:
        return out

    drawn = [render_lines(c["text"], style["max_chars"], style["max_lines"]) for c in cues]  # como en el vídeo
    longest = max((len(line) for lines_ in drawn for line in lines_), default=0)
    lines = max((len(lines_) for lines_ in drawn), default=1)
    ratio = UPPER_WIDTH_RATIO if style["uppercase"] else TEXT_WIDTH_RATIO
    text_w = longest * size_px * ratio
    text_h = lines * size_px * LINE_HEIGHT_RATIO
    safe_w, safe_h = width * style["safe_area"] / 100, height * style["safe_area"] / 100
    margin_v, margin_h = height * style["margin_v"] / 100, width * style["margin_h"] / 100
    if style["position"] == "bottom":
        top, bottom = height - margin_v - text_h, height - margin_v
    elif style["position"] == "top":
        top, bottom = margin_v, margin_v + text_h
    elif style["position"] == "custom":
        top, bottom = height * style["pos_y"] - text_h, height * style["pos_y"]
    else:
        top, bottom = (height - text_h) / 2, (height + text_h) / 2
    if top < safe_h or bottom > height - safe_h:
        out.append(
            _issue(
                "outside_safe_area",
                "warning",
                f"El bloque de texto queda fuera del área segura del {style['safe_area']:g} % "
                "(sube el margen vertical o reduce el tamaño).",
            )
        )
    if text_w > width - 2 * max(safe_w, margin_h):
        out.append(
            _issue(
                "outside_safe_area",
                "warning",
                "Las líneas más largas no caben dentro de los márgenes: reduce el tamaño o los caracteres por línea.",
            )
        )
    if width < height and style["position"] == "bottom" and style["margin_v"] < 15:
        out.append(
            _issue(
                "platform_ui",
                "info",
                "En video vertical, los botones de las redes sociales cubren la parte baja: considera un margen vertical ≥ 15 %.",
            )
        )
    return out


def validate_cues(cues: list[dict], style: dict | None, width: int, height: int, frame: int) -> dict:
    """Informe: lista de problemas y recuento por gravedad. `frame` es la duración de un fotograma en flicks.
    Los caracteres por línea son los que caben en este lienzo (en vertical, menos que en horizontal)."""
    style = fit_style(normalize_style(style), width, height)
    issues: list[dict] = []
    ordered = sorted(cues, key=lambda c: (c["start"], c["end"]))
    for i, cue in enumerate(ordered):
        first, last = cue["words"][0], cue["words"][-1]
        dur = _secs(cue["end"] - cue["start"])
        chars = len(cue["text"])
        lead = _secs(first["start"] - cue["start"])
        if lead > EARLY_S:
            issues.append(
                _issue("early", "warning", f"Aparece {lead:.2f} s antes de que se diga la primera palabra.", cue, True)
            )
        elif -lead > LATE_S:
            issues.append(
                _issue("late", "warning", f"Aparece {-lead:.2f} s después de que empezara a decirse.", cue, True)
            )
        tail = _secs(cue["end"] - last["end"])
        if tail > LINGER_S:
            issues.append(
                _issue("lingers", "warning", f"Se queda {tail:.2f} s en pantalla tras la última palabra.", cue, True)
            )
        if dur < MIN_DURATION_S and chars > 3:
            issues.append(
                _issue(
                    "too_short",
                    "warning",
                    f"Dura solo {dur:.2f} s; mínimo recomendado {MIN_DURATION_S:g} s.",
                    cue,
                    True,
                )
            )
        elif dur > 0 and chars / dur > MAX_CPS:
            issues.append(
                _issue(
                    "fast_reading",
                    "warning",
                    f"Se lee a {chars / dur:.0f} caracteres por segundo (máximo recomendado {MAX_CPS:g}).",
                    cue,
                    True,
                )
            )
        wrapped = wrap_lines(cue["text"], style["max_chars"], style["max_lines"])
        # En modo «palabra por palabra» solo se ve una palabra a la vez: el largo del subtítulo completo no importa.
        if style["mode"] != "word" and (
            len(wrapped) > style["max_lines"]
            or any(len(line) > style["max_chars"] for line in wrapped)
            or chars > style["max_chars"] * style["max_lines"]
        ):
            issues.append(
                _issue(
                    "too_long",
                    "error",
                    f"El texto ({chars} caracteres) no cabe en {style['max_lines']} líneas de {style['max_chars']}.",
                    cue,
                    True,
                )
            )
        if cue["cut_words"] or cue["partial"]:
            issues.append(
                _issue(
                    "cut_words",
                    "warning",
                    "Hay palabras cortadas por un borde de clip: el subtítulo está incompleto.",
                    cue,
                    False,
                )
            )
        if cue["uncertain"]:
            n = sum(1 for w in cue["words"] if w.get("uncertain"))
            issues.append(
                _issue(
                    "uncertain",
                    "info",
                    f"{n} palabra{'s' if n > 1 else ''} dudosa{'s' if n > 1 else ''}: revisa el texto.",
                    cue,
                    False,
                )
            )
        if i + 1 < len(ordered):
            nxt = ordered[i + 1]
            if cue["end"] > nxt["start"] + frame:
                over = _secs(cue["end"] - nxt["start"])
                issues.append(
                    _issue("overlap", "error", f"Se solapa {over:.2f} s con el siguiente subtítulo.", cue, True)
                )
    issues += style_issues(style, ordered, width, height)
    counts = {"error": 0, "warning": 0, "info": 0}
    for it in issues:
        counts[it["severity"]] += 1
    return {"issues": issues, "counts": counts, "cues": len(ordered)}
