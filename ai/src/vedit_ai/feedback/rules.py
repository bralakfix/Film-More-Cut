"""Intérprete por reglas: entiende en español, sin modelo y de forma determinista, los comentarios más habituales.

Es el camino rápido (milisegundos) y el que se puede probar con exactitud. Lo que no reconoce con seguridad pasa al modelo de
lenguaje local, o queda como nota si no hay modelo. El tipo del comentario (audio, color, subtítulos…) afina la lectura.
"""

from __future__ import annotations

import re
import unicodedata

from .intents import STICKERS, Interpretation

_NUM = r"(\d+(?:[.,]\d+)?)"


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def _num(m: re.Match | None, group: int = 1) -> float | None:
    return float(m.group(group).replace(",", ".")) if m else None


def _quoted(original: str) -> str | None:
    m = re.search(r"[«\"“'‘]([^»\"”'’]{1,200})[»\"”'’]", original)
    if m:
        return m.group(1).strip()
    m = re.search(r"(?:dice|decir|diga|ponga|poner|escribe|cambia(?:r)? por|a)\s*[:：]\s*(.{2,200})$", original, re.I)
    return m.group(1).strip().strip(".") if m else None


_NAME = r"([^\W\d_][\w.-]{1,39})"
_SPEAKER_PATTERNS = (
    rf"\b(?:en realidad|realmente|de verdad|mas bien|más bien)\s+(?:es|era|habla|hablaba|lo dice|la dice|lo dijo)\s+(?:a\s+)?{_NAME}",
    rf"\bsino\s+(?:a\s+)?{_NAME}",
    rf"\b(?:hablante|etiqueta)\s+(?:correct[oa]\s+)?(?:es|era|debe ser|deberia ser|debería ser|:)\s*{_NAME}",
    rf"\b(?:lo dice|la dice|lo dijo|habla|es la voz de|la voz es de|es de)\s+{_NAME}",
)
_NOT_NAMES = {
    "el",
    "la",
    "los",
    "las",
    "un",
    "una",
    "otro",
    "otra",
    "que",
    "quien",
    "quién",
    "mal",
    "bien",
    "este",
    "esta",
}


def speaker_name(original: str) -> str | None:
    """Nombre de quien habla de verdad en un comentario como «se puso a Ana cuando en realidad es Luis»."""
    for pattern in _SPEAKER_PATTERNS:
        for m in re.finditer(pattern, original, re.I):
            name = m.group(1).strip(".-")
            if name.lower() not in _NOT_NAMES:
                return name
    return None


def _hit(text: str, *patterns: str) -> bool:
    return any(re.search(p, text) for p in patterns)


# ---- Imágenes y stickers (etapa 11 del plan A–H) -----------------------------------------------------------------------
_STICKER_WORDS = (  # el orden importa: «flecha indicadora» antes que «flecha»
    ("arrow_pulse", r"\bflecha (indicadora|animada|que (late|parpadea))\b"),
    ("arrow", r"\bflecha\b"),
    ("star", r"\b(estrella|estrellita|destello)\b"),  # «brillo» no: «pon más brillo» es color
    ("check", r"\b(check|palomita|visto bueno|verificad[oa]|sello verificado)\b"),
    ("bubble", r"\b(bocadillo|globo de (texto|dialogo)|burbuja de dialogo)\b"),
    ("new", r"\b(nuevo|nueva|etiqueta (de )?nuevo)\b"),
    ("offer", r"\b(oferta|descuento|rebaja|promo(cion)?)\b"),
    ("frame", r"\b(marco|recuadro luminoso|neon)\b"),
    ("rec", r"\b(rec|grabando|visor de camara)\b"),
)
_STICKER_ASK = r"\b(sticker|stickers|pegatina|emoji|emoticono)\b"
_PUT = r"\b(pon|ponle|poner|agrega|agregar|anade|añade|inserta|mete|coloca|colocar|aparezca|salga)\b"
_POSITIONS = (  # combinadas antes que las simples
    ("top_left", r"\b(arriba a la izquierda|esquina superior izquierda|superior izquierd[ao]|izquierda arriba)\b"),
    ("top_right", r"\b(arriba a la derecha|esquina superior derecha|superior derech[ao]|derecha arriba)\b"),
    ("bottom_left", r"\b(abajo a la izquierda|esquina inferior izquierda|inferior izquierd[ao]|izquierda abajo)\b"),
    ("bottom_right", r"\b(abajo a la derecha|esquina inferior derecha|inferior derech[ao]|derecha abajo)\b"),
    ("center", r"\b(en el centro|al centro|centrad[ao]|en medio)\b"),
    ("top", r"\b(arriba|en la parte de arriba|parte superior)\b"),
    ("bottom", r"\b(abajo|en la parte de abajo|parte inferior)\b"),
    ("left", r"\b(a la izquierda|lado izquierdo)\b"),
    ("right", r"\b(a la derecha|lado derecho)\b"),
)


def position_in(text: str) -> str | None:
    """Posición en el cuadro que pide el comentario («arriba a la derecha» → top_right), o None si no dice ninguna."""
    t = fold(text)
    return next((key for key, pattern in _POSITIONS if re.search(pattern, t)), None)


def seconds_in(text: str) -> float | None:
    """Duración pedida («durante 5 s», «3 segundos», «por 2 seg»), entre 0,5 y 60 s; None si no dice ninguna."""
    m = re.search(rf"{_NUM}\s*(?:segundos|segundo|seg|s)\b", fold(text))
    value = _num(m)
    return max(0.5, min(60.0, value)) if value else None


def sticker_in(text: str) -> str | None:
    t = fold(text)
    return next((key for key, pattern in _STICKER_WORDS if re.search(pattern, t)), None)


def interpret_attachment(text: str, attachment: dict) -> Interpretation:
    """Comentario con un adjunto: lo que pide es ponerlo. El texto solo afina dónde y cuánto tiempo."""
    position = attachment.get("position") or position_in(text)
    params: dict = {"kind": attachment["kind"], "position": position, "seconds": seconds_in(text)}
    if attachment["kind"] == "image":
        params["media_id"] = attachment.get("media_id")
        what = "la imagen adjunta"
    else:
        params["template"] = attachment.get("template")
        what = "el sticker adjunto"
    return Interpretation("add_graphic", 0.95, "rules", f"Poner {what} en el tramo del comentario.", params=params)


def interpret(text: str, type_hint: str = "general") -> Interpretation | None:
    """Intención del comentario, o None si no se reconoce con seguridad."""
    t = fold(text)
    allowed = {  # el tipo del comentario limita lo que puede significar
        "audio": {"volume", "denoise", "shorten_pause"},
        "color": {"color"},
        "captions": {"caption_text", "caption_speaker"},
        "graphic": {"add_graphic", "zoom"},
        "cut": {"remove_phrase", "shorten_pause", "split", "speed", "transition", "fade"},
    }.get(type_hint)

    def ok(intent: str) -> bool:
        return allowed is None or intent in allowed

    # ---- Stickers e imágenes sin adjunto (etapa 11). Antes que «quién habla»: «pon una etiqueta de oferta» es un
    # sticker, no una corrección de hablante. Nunca si habla de subtítulos, títulos o rótulos. -----------------------------
    if ok("add_graphic") and not _hit(t, r"\b(subtitulo|subtitulos|titulo|rotulo|tarjeta|hablante)\b"):
        sticker = sticker_in(text)
        if _hit(t, _STICKER_ASK) or (sticker and _hit(t, _PUT)):
            params = {"kind": "sticker", "position": position_in(text), "seconds": seconds_in(text)}
            if sticker:
                params["template"] = STICKERS[sticker]["template"]
                return Interpretation(
                    "add_graphic", 0.85, "rules", f"Sticker «{STICKERS[sticker]['label']}».", params=params
                )
            options = ", ".join(s["label"] for s in STICKERS.values())
            return Interpretation(
                "none", 0.4, "rules", "Pide un sticker, pero no dice cuál.",
                question=f"¿Qué sticker? Los incluidos son: {options}. También puedes adjuntar uno tuyo con «Sticker…».",
            )  # fmt: skip
        if _hit(t, _PUT) and _hit(t, r"\b(imagen|foto|fotografia|logo|logotipo|dibujo|meme|gif)\b"):
            return Interpretation(
                "none", 0.4, "rules", "Pide una imagen, pero el comentario no trae ninguna adjunta.",
                question="Adjunta la imagen con «Imagen…» en el comentario: el editor no genera ni busca imágenes.",
            )  # fmt: skip

    # ---- Quién habla (antes que el texto: «el subtítulo está mal etiquetado» no pide cambiar el texto) ----------
    if ok("caption_speaker") and _hit(
        t, r"\b(hablante|hablantes|etiquet\w*|lo dice|la dice|es la voz|voz de)\b", r"\ben realidad (es|era|habla)\b"
    ):
        name = speaker_name(text)
        if name:
            return Interpretation(
                "caption_speaker", 0.85, "rules", f"El subtítulo es de otra persona: {name}.", params={"speaker": name}
            )
        return Interpretation(
            "none",
            0.4,
            "rules",
            "El subtítulo tiene mal puesto quién habla, pero el comentario no dice quién es.",
            question="¿Quién habla en realidad? Por ejemplo: «en realidad es Ana».",
        )

    # ---- Texto de un subtítulo -------------------------------------------------------------------
    if ok("caption_text") and _hit(
        t, r"\b(subtitulo|texto del subtitulo|subtitulos)\b", r"\bdice mal\b", r"\bcorrige\b.*\b(dice|texto)\b"
    ):
        new = _quoted(text)
        if new:
            return Interpretation(
                "caption_text", 0.9, "rules", "Texto del subtítulo indicado entre comillas.", params={"text": new}
            )
        return Interpretation(
            "none",
            0.4,
            "rules",
            "Es una corrección de subtítulos, pero no indica el texto nuevo.",
            question="¿Qué debe decir el subtítulo? Escríbelo entre comillas.",
        )

    # ---- Gráficos --------------------------------------------------------------------------------
    if ok("add_graphic") and _hit(
        t,
        r"\b(pon|agrega|anade|añade|inserta|mete|coloca)\b.*\b(titulo|rotulo|tarjeta|grafico|resaltado)\b",
        r"\bresalta\b",
    ):
        shown = _quoted(text) or ""
        if _hit(t, r"\brotulo\b.*\b(nombre|presenta)\b", r"\bnombre\b"):
            template = "lower_third"
        elif _hit(t, r"\bresalta\b|\bresaltado\b"):
            template = "highlight"
        elif _hit(t, r"\btarjeta\b"):
            template = "card"
        else:
            template = "title"
        conf = 0.85 if shown else 0.6
        return Interpretation(
            "add_graphic",
            conf,
            "rules",
            f"Gráfico «{template}» con el texto indicado." if shown else "Gráfico sin texto indicado.",
            question="" if shown else "¿Qué texto debe llevar el gráfico?",
            params={"template": template, "text": shown, "seconds": 4},
        )

    # ---- Quitar / acortar -------------------------------------------------------------------------
    if ok("shorten_pause") and _hit(
        t,
        r"\b(acorta|reduce|recorta|quita|elimina|baja)\b.*\b(pausa|silencio|espera)\b",
        r"\b(demasiad[ao]s?|mucho)\b.*\b(pausa|silencio)\b",
        r"\bsilencio\b.*\b(largo|incomodo)\b",
    ):
        return Interpretation("shorten_pause", 0.88, "rules", "Pide acortar la pausa en este punto.")
    if ok("remove_phrase"):
        m = re.search(
            r"\b(?:quita|elimina|borra|corta|saca)\b.*?\b(?:los )?(?P<dir>ultimos|primeros|siguientes)?\s*(?P<n>\d+(?:[.,]\d+)?)\s*(?:segundos|seg|s)\b",
            t,
        )
        if m:
            secs = float(m.group("n").replace(",", "."))
            direction = (
                "after"
                if m.group("dir") in ("siguientes", "primeros")
                else "before"
                if m.group("dir") == "ultimos"
                else "around"
            )
            return Interpretation(
                "remove_phrase",
                0.85,
                "rules",
                f"Quitar {secs:g} s ({direction}).",
                params={"scope": "seconds", "seconds": secs, "direction": direction},
            )
        if _hit(
            t,
            r"\b(quita|elimina|borra|corta|saca)\b.*\b(frase|oracion|parte)\b",
            r"\b(quita|elimina|borra|saca)\b.*\b(esto|eso)\b",
            r"\bno hace falta esta (frase|parte)\b",
            r"\bsobra (esta|esa) (frase|parte)\b",
        ):
            return Interpretation(
                "remove_phrase", 0.8, "rules", "Quitar la frase que se oye en este punto.", params={"scope": "sentence"}
            )

    # ---- Audio ------------------------------------------------------------------------------------
    if ok("denoise") and _hit(t, r"\b(ruido|siseo|zumbido|estatica)\b", r"limpia (el )?audio"):
        return Interpretation("denoise", 0.85, "rules", "Reducir el ruido de fondo.")
    if ok("volume") and _hit(t, r"\b(volumen|musica|voz|fuerte|bajo|alto|audio)\b"):
        up = _hit(
            t,
            r"\b(sube|subir|aumenta|mas fuerte|mas alto|mas volumen|se oye muy bajo|se escucha muy bajo|muy bajito)\b",
        )
        down = _hit(
            t, r"\b(baja|bajar|reduce|mas bajo|mas suave|menos volumen|demasiado fuerte|muy fuerte|muy alto|tapa)\b"
        )
        if up != down:
            target = (
                "music"
                if _hit(t, r"\bmusica\b|\bfondo\b")
                else "voice"
                if _hit(t, r"\b(voz|habla|dialogo|narracion)\b")
                else "any"
            )
            db = _num(re.search(rf"{_NUM}\s*db", t))
            delta = (db if db is not None else 4.0) * (1 if up else -1)
            return Interpretation(
                "volume", 0.85 if target != "any" else 0.7, "rules",
                f"{'Subir' if up else 'Bajar'} el volumen {abs(delta):g} dB ({target}).",
                question="" if target != "any" else "¿Del audio principal, de la voz o de la música?",
                params={"target": target, "delta_db": delta},
            )  # fmt: skip

    # ---- Color ------------------------------------------------------------------------------------
    if ok("color"):
        for adjust, patterns in (
            ("brighter", (r"\b(mas brillo|muy oscur[oa]|se ve oscur[oa]|aclara|ilumina)\b",)),
            ("darker", (r"\b(menos brillo|muy brillante|sobreexpuest[oa]|quemad[oa]|oscurece)\b",)),
            ("more_contrast", (r"\bmas contraste\b",)),
            ("less_contrast", (r"\bmenos contraste\b",)),
            ("more_saturation", (r"\b(mas saturacion|mas color|colores apagados|se ve apagad[oa])\b",)),
            ("less_saturation", (r"\b(menos saturacion|muy saturad[oa]|menos color)\b",)),
            ("warmer", (r"\b(mas calid[oa]|mas calor|tono calido)\b",)),
            ("cooler", (r"\b(mas fri[oa]|tono frio|menos calid[oa])\b",)),
        ):
            if _hit(t, *patterns):
                return Interpretation("color", 0.85, "rules", f"Ajuste de color: {adjust}.", params={"adjust": adjust})

    # ---- Imagen y ritmo ---------------------------------------------------------------------------
    if ok("transition") and _hit(t, r"\b(transicion|disolvencia|fundido cruzado|cortinilla|barrido)\b"):
        kind = (
            "fadeblack"
            if "negro" in t
            else "fadewhite"
            if "blanco" in t
            else "wipe"
            if _hit(t, r"cortinilla|barrido")
            else "slide"
            if "desliza" in t
            else "crossfade"
        )
        return Interpretation(
            "transition",
            0.82,
            "rules",
            f"Transición «{kind}» en el corte más cercano.",
            params={"kind": kind, "seconds": 0.5},
        )
    if ok("fade") and _hit(t, r"\b(fundido|desvanece|aparece poco a poco|fade)\b"):
        return Interpretation(
            "fade",
            0.82,
            "rules",
            "Fundido de entrada o salida.",
            params={"edge": "out" if _hit(t, r"\b(salida|final|termina|se va)\b") else "in", "seconds": 1.0},
        )
    if ok("speed"):
        if _hit(t, r"\b(mas rapido|acelera|aceleralo|muy lento|va lento)\b"):
            return Interpretation(
                "speed",
                0.85,
                "rules",
                "Acelerar el clip.",
                params={"factor": _num(re.search(rf"x\s*{_NUM}|{_NUM}\s*x", t)) or 1.25},
            )
        if _hit(t, r"\b(mas lento|ralentiza|camara lenta|muy rapido)\b"):
            return Interpretation("speed", 0.85, "rules", "Ralentizar el clip.", params={"factor": 0.75})
    if ok("zoom") and _hit(t, r"\b(acerca|acercamiento|zoom|mas cerca)\b"):
        return Interpretation("zoom", 0.85, "rules", "Acercar la imagen.", params={"amount": 1.3})
    if ok("split") and _hit(t, r"\b(corta|divide|separa|parte)\b.*\b(aqui|ahi|este punto)\b"):
        return Interpretation("split", 0.85, "rules", "Dividir el clip en este punto.")
    return None
