"""Operaciones de edición de subtítulos. Se registran en el mismo mecanismo reversible que la línea de tiempo
(`apply_edit`), así que cada cambio —manual, automático o futuro de la IA— se guarda como parche y se puede deshacer.

Los manejadores reciben el contexto de edición (`_Ctx`) y lo modifican; el diff y la validación los hace apply_edit.
"""

from __future__ import annotations

import copy
import difflib
import re
from collections.abc import Callable

from ..timeline.model import fail
from .model import F, SegmentRules, find_segment, find_set, join_words
from .project import cue_to_source, find_cue, project_cues
from .segment import MIN_WORD_FLICKS, group_words
from .style import fit_style, normalize_style
from .validate import MIN_DURATION_S, validate_cues

_PUNCT = re.compile(r"[^\wáéíóúüñÁÉÍÓÚÜÑ]+")


def _norm(token: str) -> str:
    return _PUNCT.sub("", token.lower())


def _set(ctx, set_id: str) -> dict:
    for s in ctx.captions:
        if s["id"] == set_id:
            return s
    raise fail("caption_unknown_set", "Esos subtítulos no existen.", set_id)


def _segment(cset: dict, segment_id: str) -> tuple[int, dict]:
    for i, s in enumerate(cset["segments"]):
        if s["id"] == segment_id:
            return i, s
    raise fail("caption_unknown_segment", "Ese subtítulo no existe.", segment_id)


def _short(text: str, n: int = 36) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _style(ctx) -> dict:
    return normalize_style(ctx.caption_style)


# ---- Conjuntos ---------------------------------------------------------------------------------------


def captions_set(ctx, a: dict) -> str:
    """Añade o reemplaza (por medio) el conjunto de subtítulos. Lo usa la transcripción."""
    new = copy.deepcopy(a["set"])
    if new["media_id"] not in ctx.media:
        raise fail("unknown_media", "Ese medio no está en el proyecto.", new["media_id"])
    for i, s in enumerate(ctx.captions):
        if s["media_id"] == new["media_id"]:
            new["id"] = s["id"]
            ctx.captions[i] = new
            ctx.info["set_id"] = new["id"]
            return a.get("label") or "Reemplazar subtítulos"
    ctx.captions.append(new)
    ctx.info["set_id"] = new["id"]
    return a.get("label") or "Añadir subtítulos"


def captions_remove(ctx, a: dict) -> str:
    cset = _set(ctx, a["set_id"])
    ctx.captions.remove(cset)
    return "Eliminar subtítulos"


# ---- Texto -------------------------------------------------------------------------------------------


def _retokenize(old: list[dict], text: str, ids: Callable[[], str]) -> list[dict]:
    """Reconstruye las palabras de un subtítulo a partir del texto editado, conservando los tiempos de las palabras que
    siguen siendo las mismas y repartiendo el tiempo disponible entre las nuevas."""
    tokens = text.split()
    sm = difflib.SequenceMatcher(a=[_norm(w["text"]) for w in old], b=[_norm(t) for t in tokens], autojunk=False)
    out: list[dict] = []
    t_start, t_end = old[0]["start"], old[-1]["end"]

    def spread(lo: int, hi: int, toks: list[str], source: list[dict] | None) -> list[dict]:
        if hi - lo < len(toks) * MIN_WORD_FLICKS:
            hi = lo + len(toks) * MIN_WORD_FLICKS
        weights = [max(1, len(t)) for t in toks]
        total, cursor, res = sum(weights), lo, []
        for i, (tok, wt) in enumerate(zip(toks, weights, strict=True)):
            end = hi if i + 1 == len(toks) else cursor + (hi - lo) * wt // total
            word = {
                "id": source[i]["id"] if source and len(source) == len(toks) else ids(),
                "text": tok,
                "start": cursor,
                "end": max(end, cursor + MIN_WORD_FLICKS),
            }
            if source and len(source) == len(toks) and "probability" in source[i]:
                word["probability"] = source[i]["probability"]
            res.append(word)
            cursor = word["end"]
        return res

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                w = dict(old[i1 + k])
                if w["text"] != tokens[j1 + k]:
                    w["text"] = tokens[j1 + k]
                    w.pop("uncertain", None)  # el usuario la escribió: ya no es dudosa
                out.append(w)
        elif tag in ("replace", "insert"):
            lo = out[-1]["end"] if out else t_start
            hi = old[i2]["start"] if i2 < len(old) else t_end
            if tag == "replace":
                lo, hi = old[i1]["start"], old[i2 - 1]["end"]
            out.extend(
                spread(lo, max(hi, lo + MIN_WORD_FLICKS), tokens[j1:j2], old[i1:i2] if tag == "replace" else None)
            )
        # delete: las palabras quitadas desaparecen
    # Tiempos monótonos
    prev = 0
    for w in out:
        w["start"] = max(w["start"], prev)
        w["end"] = max(w["end"], w["start"] + MIN_WORD_FLICKS)
        prev = w["end"]
    return out


def caption_edit_text(ctx, a: dict) -> str:
    cset = _set(ctx, a["set_id"])
    _i, seg = _segment(cset, a["segment_id"])
    text = (a.get("text") or "").strip()
    if not text:
        raise fail("caption_empty", "El subtítulo no puede quedar vacío; usa «Eliminar subtítulo».")
    if text == join_words(seg["words"]):
        raise fail("no_change", "El texto no cambia.")
    seg["words"] = _retokenize(seg["words"], text, ctx.ids)
    seg.pop("start", None)
    seg.pop("end", None)
    return f"Editar subtítulo: {_short(text)}"


def caption_word(ctx, a: dict) -> str:
    cset = _set(ctx, a["set_id"])
    _i, seg = _segment(cset, a["segment_id"])
    word = next((w for w in seg["words"] if w["id"] == a["word_id"]), None)
    if word is None:
        raise fail("caption_unknown_word", "Esa palabra no existe.", a["word_id"])
    if "emphasis" in a:
        word["emphasis"] = bool(a["emphasis"])
        if not word["emphasis"]:
            word.pop("emphasis")
    if "uncertain" in a and not a["uncertain"]:
        word.pop("uncertain", None)  # confirmada por el usuario
    return f"Palabra «{_short(word['text'])}»: " + ("resaltar" if a.get("emphasis") else "ajustar")


# ---- Estructura --------------------------------------------------------------------------------------


def caption_split(ctx, a: dict) -> str:
    cset = _set(ctx, a["set_id"])
    i, seg = _segment(cset, a["segment_id"])
    k = a.get("index")
    if not isinstance(k, int) or not 1 <= k < len(seg["words"]):
        raise fail("caption_bad_split", "El punto de división debe quedar entre dos palabras.")
    right = {"id": ctx.ids(), "words": seg["words"][k:]}
    if "end" in seg:
        right["end"] = seg.pop("end")
    seg["words"] = seg["words"][:k]
    cset["segments"].insert(i + 1, right)
    ctx.info["segment_id"] = right["id"]
    return "Dividir subtítulo"


def caption_merge(ctx, a: dict) -> str:
    cset = _set(ctx, a["set_id"])
    i, seg = _segment(cset, a["segment_id"])
    if i + 1 >= len(cset["segments"]):
        raise fail("caption_bad_merge", "No hay un subtítulo siguiente con el que unir.")
    nxt = cset["segments"].pop(i + 1)
    seg["words"] = seg["words"] + nxt["words"]
    if "end" in nxt:
        seg["end"] = nxt["end"]
    else:
        seg.pop("end", None)
    return "Unir subtítulos"


def caption_delete(ctx, a: dict) -> str:
    cset = _set(ctx, a["set_id"])
    _i, seg = _segment(cset, a["segment_id"])
    cset["segments"].remove(seg)
    return f"Eliminar subtítulo: {_short(join_words(seg['words']))}"


def caption_resegment(ctx, a: dict) -> str:
    """Vuelve a agrupar TODAS las palabras del conjunto con las reglas de legibilidad (descarta divisiones y tiempos manuales)."""
    cset = _set(ctx, a["set_id"])
    style = fit_style(_style(ctx), ctx.settings["width"], ctx.settings["height"])  # lo que cabe en este lienzo
    rules = SegmentRules(max_chars=style["max_chars"], max_lines=style["max_lines"], **a.get("rules", {}))
    words = [w for s in cset["segments"] for w in s["words"]]
    cset["segments"] = [{"id": ctx.ids(), "words": g} for g in group_words(words, rules)]
    return "Reagrupar subtítulos"


# ---- Tiempo -----------------------------------------------------------------------------------------


def caption_cue_timing(ctx, a: dict) -> str:
    """Ajusta la entrada y/o la salida de un subtítulo del MONTAJE (tiempos de la línea de tiempo) guardándolas en
    tiempo de origen, de modo que sigan al contenido si luego se mueve el clip."""
    cue = find_cue(ctx.result_doc(), a["cue_id"])
    if cue is None:
        raise fail("caption_unknown_cue", "Ese subtítulo no está visible en el montaje.", a["cue_id"])
    cset = _set(ctx, cue["set_id"])
    _i, seg = _segment(cset, cue["segment_id"])
    frame = ctx.grid.frame
    start = ctx.grid.snap(a.get("start", cue["start"]))
    end = ctx.grid.snap(a.get("end", cue["end"]))
    if end - start < frame:
        raise fail("caption_bad_timing", "El subtítulo debe durar al menos un fotograma.")
    if start < 0:
        raise fail("caption_bad_timing", "El subtítulo no puede empezar antes de cero.")
    if "start" in a:
        seg["start"] = cue_to_source(cue, start)
    if "end" in a:
        seg["end"] = cue_to_source(cue, end)
    if seg.get("start", 0) < 0:
        raise fail("caption_bad_timing", "Ese tiempo cae antes del inicio del medio.")
    return "Ajustar tiempos del subtítulo"


def caption_shift(ctx, a: dict) -> str:
    """Desplaza TODA la sincronización de un conjunto (p. ej. +0,2 s si el audio y las marcas van desfasados)."""
    cset = _set(ctx, a["set_id"])
    delta = a.get("delta")
    if not isinstance(delta, int) or delta == 0:
        raise fail("bad_argument", "Indica un desplazamiento distinto de cero.")
    first = cset["segments"][0]["words"][0]["start"] if cset["segments"] else 0
    if first + delta < 0:
        raise fail("caption_bad_timing", "El desplazamiento dejaría subtítulos antes del inicio del medio.")
    for seg in cset["segments"]:
        for w in seg["words"]:
            w["start"] += delta
            w["end"] += delta
        for key in ("start", "end"):
            if key in seg:
                seg[key] += delta
    return f"Desplazar subtítulos {delta / F:+.2f} s"


# ---- Estilo y correcciones --------------------------------------------------------------------------


# ---- Hablantes ------------------------------------------------------------------------------------------

# Colores por defecto, distintos entre sí y legibles sobre video con contorno negro (el amarillo es el de resalte).
SPEAKER_PALETTE = ("#4FC3F7", "#FFB74D", "#81C784", "#F06292", "#BA68C8", "#4DD0E1", "#E57373", "#AED581")
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def speaker_names(cset: dict) -> list[str]:
    """Nombres de hablante de las palabras, en orden de aparición."""
    seen: dict[str, None] = {}
    for seg in cset["segments"]:
        for w in seg["words"]:
            if w.get("speaker"):
                seen.setdefault(w["speaker"], None)
    return list(seen)


def with_speaker_colors(cset: dict) -> dict:
    """Una entrada por hablante etiquetado: conserva el color que ya tuviera y da uno de la paleta a los nuevos.
    Quita las de nombres que ya no aparecen."""
    old = {s["name"].strip().lower(): s["color"] for s in cset.get("speakers") or []}
    used = set(old.values())
    free = [c for c in SPEAKER_PALETTE if c not in used] or list(SPEAKER_PALETTE)
    out = []
    for i, name in enumerate(speaker_names(cset)):
        color = old.get(name.strip().lower()) or free[i % len(free)]
        out.append({"name": name, "color": color})
    new = {**cset, "speakers": out}
    if not out:
        new.pop("speakers")
    return new


def captions_speakers(ctx, a: dict) -> str:
    """Cambia el color del texto de los hablantes (`speakers`: [{name, color}]) de un conjunto de subtítulos."""
    cset = _set(ctx, a["set_id"])
    known = {n.strip().lower(): n for n in speaker_names(cset)}
    current = {s["name"].strip().lower(): s for s in cset.get("speakers") or []}
    for item in a["speakers"]:
        key = str(item.get("name", "")).strip().lower()
        if key not in known:
            raise fail("caption_unknown_speaker", f"Ningún subtítulo es de «{item.get('name')}».")
        if not isinstance(item.get("color"), str) or not _HEX.match(item["color"]):
            raise fail("caption_bad_color", "El color debe ser #RRGGBB.", item.get("color"))
        current[key] = {"name": known[key], "color": item["color"].upper()}
    merged = [current[n.strip().lower()] for n in speaker_names(cset) if n.strip().lower() in current]
    if merged == (cset.get("speakers") or []):
        raise fail("no_change", "Los colores no cambian.")
    cset["speakers"] = merged
    return "Colores de los hablantes"


def caption_speaker(ctx, a: dict) -> str:
    """Cambia quién habla en un subtítulo (todas sus palabras). `speaker` vacío o None lo deja sin hablante. Un nombre
    que ya existe (sin distinguir mayúsculas) se escribe igual que el existente; uno nuevo recibe un color libre."""
    cset = _set(ctx, a["set_id"])
    _i, seg = _segment(cset, a["segment_id"])
    name = " ".join(str(a.get("speaker") or "").split())
    if len(name) > 40:
        raise fail("caption_bad_speaker", "El nombre del hablante debe tener como mucho 40 caracteres.")
    known = {n.lower(): n for n in speaker_names(cset)}
    name = known.get(name.lower(), name)
    if all((w.get("speaker") or "") == name for w in seg["words"]):
        raise fail("no_change", "El hablante no cambia.")
    for w in seg["words"]:
        if name:
            w["speaker"] = name
        else:
            w.pop("speaker", None)
    colored = with_speaker_colors(cset)
    if "speakers" in colored:
        cset["speakers"] = colored["speakers"]
    else:
        cset.pop("speakers", None)
    return f"Hablante del subtítulo: {name}" if name else "Quitar el hablante del subtítulo"


def caption_style(ctx, a: dict) -> str:
    style = normalize_style(a["style"], base=None if a.get("replace") else ctx.caption_style)
    if style == ctx.caption_style:
        raise fail("no_change", "El estilo no cambia.")
    ctx.caption_style = style
    return f"Estilo de subtítulos: {style['name']}"


def captions_autofix(ctx, a: dict) -> str:
    """Corrige lo que las reglas permiten sin cambiar el texto: reparte subtítulos demasiado largos, recorta solapes,
    alarga los demasiado cortos y quita ajustes manuales que descuadran entrada/salida. Acción explícita, reversible."""
    doc = ctx.result_doc()
    style = _style(ctx)
    cues = project_cues(doc)
    fixed = 0
    by_segment: dict[str, list[dict]] = {}
    for c in cues:
        by_segment.setdefault(c["segment_id"], []).append(c)
    report = validate_cues(cues, style, ctx.settings["width"], ctx.settings["height"], ctx.grid.frame)
    ordered = sorted(cues, key=lambda c: (c["start"], c["end"]))
    next_start = {c["id"]: (ordered[i + 1]["start"] if i + 1 < len(ordered) else None) for i, c in enumerate(ordered)}
    fitted = fit_style(style, ctx.settings["width"], ctx.settings["height"])  # el mismo largo que mide el validador
    rules = SegmentRules(max_chars=fitted["max_chars"], max_lines=fitted["max_lines"])

    for issue in report["issues"]:
        if not issue["fixable"] or issue["segment_id"] is None:
            continue
        cset = _set(ctx, issue["set_id"])
        i, seg = _segment(cset, issue["segment_id"])
        owners = by_segment.get(seg["id"], [])
        code = issue["code"]
        if code == "too_long":
            groups = group_words(seg["words"], rules)
            if len(groups) > 1:
                cset["segments"][i : i + 1] = [
                    {"id": seg["id"] if k == 0 else ctx.ids(), "words": g} for k, g in enumerate(groups)
                ]
                fixed += 1
            continue
        if len(owners) != 1:
            continue  # el mismo subtítulo aparece más de una vez en el montaje: el ajuste de tiempos sería ambiguo
        cue = owners[0]
        if code in ("early", "late", "lingers"):
            if "start" in seg or "end" in seg:
                seg.pop("start", None)
                seg.pop("end", None)
                fixed += 1
                continue
            # Sin ajustes manuales: el desfase viene de la propia transcripción; se alinea con las palabras (ya lo está).
            continue
        nxt = next_start.get(cue["id"])
        if code == "overlap" and nxt is not None:
            new_end = nxt - ctx.grid.frame
            if new_end > cue["start"] + ctx.grid.frame:
                seg["end"] = cue_to_source(cue, new_end)
                fixed += 1
        elif code in ("too_short", "fast_reading"):
            want = cue["start"] + int(max(MIN_DURATION_S, len(cue["text"]) / 17.0) * F)
            limit = (nxt - ctx.grid.frame) if nxt is not None else want
            new_end = ctx.grid.snap(min(want, limit))
            if new_end > cue["end"] + ctx.grid.frame // 2:
                seg["end"] = cue_to_source(cue, new_end)
                fixed += 1
    if not fixed:
        raise fail("no_change", "No hay correcciones automáticas que aplicar.")
    ctx.info["fixed"] = fixed
    return f"Corregir subtítulos automáticamente ({fixed})"


def register(ops: dict) -> None:
    ops.update(
        {
            "captions.set": captions_set,
            "captions.remove": captions_remove,
            "captions.autofix": captions_autofix,
            "caption.edit_text": caption_edit_text,
            "caption.word": caption_word,
            "caption.split": caption_split,
            "caption.merge": caption_merge,
            "caption.delete": caption_delete,
            "caption.resegment": caption_resegment,
            "caption.cue_timing": caption_cue_timing,
            "caption.shift": caption_shift,
            "caption.style": caption_style,
            "captions.speakers": captions_speakers,
            "caption.speaker": caption_speaker,
        }
    )


__all__ = ["SPEAKER_PALETTE", "find_segment", "find_set", "register", "speaker_names", "with_speaker_colors"]
