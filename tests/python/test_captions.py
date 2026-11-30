"""Subtítulos: segmentación, proyección sobre el montaje, edición reversible, formatos, estilos y validación."""

import copy
import itertools
import json
import re

import pytest
from timeline_helpers import SEC

from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_core.jsonpatch import apply_patch
from vedit_engine.captions import (
    SegmentRules,
    build_set,
    fit_style,
    font_px,
    group_words,
    list_fonts,
    load_presets,
    normalize_style,
    parse_ass,
    parse_srt,
    parse_vtt,
    project_cues,
    to_ass,
    to_srt,
    to_vtt,
    validate_cues,
    wrap_lines,
)
from vedit_engine.captions.style import UPPER_WIDTH_RATIO
from vedit_engine.timeline import apply_edit, validate_semantics

FRAME = tb.frames_to_flicks(1, tb.parse_rate("30"))


def _ids():
    counter = itertools.count(1)
    return lambda: f"i{next(counter)}"


def words(text: str, start=0.0, wps=2.5, prob=0.95):
    """Palabras sintéticas a `wps` palabras por segundo (en el formato del trabajador de transcripción)."""
    out, t = [], start
    for tok in text.split():
        d = max(0.12, len(tok) * 0.06)
        out.append({"text": tok, "start": round(t, 3), "end": round(t + d, 3), "probability": prob})
        t += d + 0.05
    return out


def transcript(text: str, **kw):
    ws = words(text, **kw)
    return {
        "language": "es",
        "language_probability": 0.99,
        "segments": [
            {
                "start": ws[0]["start"],
                "end": ws[-1]["end"],
                "text": text,
                "avg_logprob": -0.2,
                "no_speech_prob": 0.01,
                "compression_ratio": 1.1,
                "words": ws,
            }
        ],
        "engine": {"name": "faster-whisper", "device": "cpu"},
        "stats": {},
    }


def doc_with_captions(
    text="Hola a todos. Hoy vamos a ver cómo funciona esto. Primero abrimos el programa y después importamos el video.",
    media_seconds=30.0,
):
    media = {
        "id": "m1",
        "path": "D:/v.mp4",
        "kind": "video",
        "fingerprint": "f",
        "duration": int(media_seconds * SEC),
        "probe": {
            "kind": "video",
            "audio": {"codec": "aac", "channels": 2, "sample_rate": 48000},
            "video": {"codec": "h264", "width": 1280, "height": 720, "fps": {"num": 30, "den": 1}, "rotation": 0},
        },
    }
    doc = {
        "schema_version": 4,
        "id": "p",
        "name": "T",
        "created_at": "2026-10-20T00:00:00+00:00",
        "settings": {"width": 1280, "height": 720, "fps": {"num": 30, "den": 1}, "sample_rate": 48000},
        "media": [media],
        "timeline": {"tracks": []},
        "captions": [],
        "comments": [],
    }
    cset = build_set(transcript(text), "m1", _ids())
    return doc, cset


class Ed:
    def __init__(self, doc):
        self.doc, self.history, self._n = doc, [], itertools.count(1)

    def do(self, **edit):
        r = apply_edit(self.doc, edit, ids=lambda: f"e{next(self._n)}")
        self.doc, inverse = apply_patch(self.doc, r.patch)
        validate_semantics(self.doc)
        self.history.append(inverse)
        return r

    def undo(self):
        self.doc, _ = apply_patch(self.doc, self.history.pop())


def montage(doc, cset, clips):
    """Aplica el conjunto y coloca clips [(timeline_start_s, source_in_s, duration_s), …] del medio m1."""
    ed = Ed(doc)
    ed.do(op="track.add", kind="video")
    track = ed.doc["timeline"]["tracks"][0]["id"]
    for start, src, dur in clips:
        ed.do(
            op="clip.add",
            media_id="m1",
            start=int(start * SEC),
            source_in=int(src * SEC),
            duration=int(dur * SEC),
            track_id=track,
        )
    ed.do(op="captions.set", set=cset)
    return ed


# ---- Segmentación ------------------------------------------------------------------------------------


def test_segments_break_at_sentences_and_respect_limits():
    text = (
        "Hola a todos. Hoy vamos a ver cómo funciona esto, y lo haremos paso a paso para que no quede ninguna duda "
        "sobre el proceso completo que sigue."
    )
    res = transcript(text)
    cset = build_set(res, "m1", _ids())
    rules = SegmentRules()
    for seg in cset["segments"]:
        chars = len(" ".join(w["text"] for w in seg["words"]))
        assert chars <= rules.max_total_chars
        assert (seg["words"][-1]["end"] - seg["words"][0]["start"]) <= rules.max_duration_s * tb.FLICKS_PER_SECOND
    assert cset["segments"][0]["words"][-1]["text"] == "todos."  # corta en fin de frase
    assert len(cset["segments"]) >= 3
    flat = [w["text"] for s in cset["segments"] for w in s["words"]]
    assert flat == text.split(), "segmentar nunca cambia el texto"


def test_long_pause_splits_and_tiny_fragments_merge():
    ws = words("uno dos tres", 0.0) + words("cuatro cinco seis", 5.0)
    res = {
        "language": "es",
        "segments": [{"text": "x", "start": 0, "end": 6, "avg_logprob": -0.1, "no_speech_prob": 0.0, "words": ws}],
        "engine": {},
    }
    segs = build_set(res, "m1", _ids())["segments"]
    assert [len(s["words"]) for s in segs] == [3, 3]
    ids = _ids()
    tiny = [
        {"id": ids(), "text": t, "start": int(i * 0.3 * SEC), "end": int((i * 0.3 + 0.25) * SEC)}
        for i, t in enumerate(["Sí,", "claro", "que", "sí"])
    ]
    assert len(group_words(tiny, SegmentRules())) == 1


def test_auto_adjust_can_be_disabled():
    text = "Hola a todos. Hoy vamos a ver cómo funciona esto."
    res = transcript(text)
    off = build_set(res, "m1", _ids(), auto_adjust=False)
    assert len(off["segments"]) == 1 and off["source"]["auto_adjust"] is False
    assert len(build_set(res, "m1", _ids())["segments"]) == 2


def test_uncertain_words_and_hallucinations():
    ws = words("esto es una prueba", 0.0)
    ws[2]["probability"] = 0.31
    res = {
        "language": "es",
        "engine": {},
        "segments": [
            {
                "text": "esto es una prueba",
                "start": 0,
                "end": 2,
                "avg_logprob": -0.2,
                "no_speech_prob": 0.01,
                "words": ws,
            },
            {
                "text": "Subtítulos realizados por la comunidad de Amara.org",
                "start": 5,
                "end": 7,
                "avg_logprob": -0.9,
                "no_speech_prob": 0.7,
                "words": words("Subtítulos realizados por la comunidad de Amara.org", 5.0),
            },
            {
                "text": "Gracias por ver",
                "start": 8,
                "end": 9,
                "avg_logprob": -0.1,
                "no_speech_prob": 0.0,
                "words": words("Gracias por ver", 8.0),
            },
        ],
    }
    cset = build_set(res, "m1", _ids())
    flat = [w for s in cset["segments"] for w in s["words"]]
    assert [w["text"] for w in flat if w.get("uncertain")] == ["una"]
    assert not any("Amara" in w["text"] for w in flat), "la alucinación de baja confianza se descarta"
    assert any(w["text"] == "ver" for w in flat), "una frase similar pero segura se conserva"
    assert len(cset["source"]["dropped_segments"]) == 1


def test_word_times_are_monotonic_and_positive():
    ws = [
        {"text": "a", "start": 1.0, "end": 1.0, "probability": 0.9},
        {"text": "b", "start": 0.9, "end": 1.2, "probability": 0.9},
    ]
    res = {
        "language": "es",
        "engine": {},
        "segments": [{"text": "a b", "start": 0, "end": 2, "avg_logprob": -0.1, "no_speech_prob": 0, "words": ws}],
    }
    flat = [w for s in build_set(res, "m1", _ids())["segments"] for w in s["words"]]
    assert all(w["end"] > w["start"] for w in flat) and flat[1]["start"] >= flat[0]["end"]


# ---- Proyección sobre el montaje --------------------------------------------------------------------


def test_projection_follows_clip_position():
    doc, cset = doc_with_captions()
    ed = montage(doc, cset, [(10, 0, 20)])  # el clip empieza en 10 s del montaje
    cues = project_cues(ed.doc)
    first_src = cset["segments"][0]["words"][0]["start"]
    assert cues[0]["start"] == first_src + 10 * SEC
    assert [c["text"] for c in cues] == [" ".join(w["text"] for w in s["words"]) for s in cset["segments"]]
    clip = ed.doc["timeline"]["tracks"][0]["clips"][0]["id"]
    ed.do(op="clip.move", clip_id=clip, start=15 * SEC)
    assert project_cues(ed.doc)[0]["start"] == first_src + 15 * SEC


def test_projection_after_cut_removes_and_shifts():
    """Se elimina la sección 2–5 s del origen: lo que queda detrás se adelanta 3 s y lo eliminado desaparece."""
    doc, cset = doc_with_captions()
    full = {w["id"]: w for s in cset["segments"] for w in s["words"]}
    ed = montage(doc, cset, [(0, 0, 30)])
    clip = ed.doc["timeline"]["tracks"][0]["clips"][0]["id"]
    ed.do(op="clip.split", clip_id=clip, time=2 * SEC)
    right = ed.doc["timeline"]["tracks"][0]["clips"][1]["id"]
    ed.do(op="clip.split", clip_id=right, time=5 * SEC)
    middle = ed.doc["timeline"]["tracks"][0]["clips"][1]["id"]
    ed.do(op="clip.delete", clip_ids=[middle], ripple=True)

    shown = [w for c in project_cues(ed.doc) for w in c["words"]]
    for w in shown:
        src = full[w["id"]]
        assert w["start"] == (src["start"] if src["start"] < 2 * SEC else src["start"] - 3 * SEC)
        assert not (2 * SEC <= src["start"] < 5 * SEC), "una palabra de la sección eliminada no debe aparecer"
    hidden = [i for i, w in full.items() if 2 * SEC <= w["start"] < 5 * SEC]
    assert hidden and not set(hidden) & {w["id"] for w in shown}


def test_word_straddling_a_cut_is_dropped_and_counted():
    doc, cset = doc_with_captions()
    target = cset["segments"][1]["words"][2]
    ed = montage(doc, cset, [(0, 0, 30)])
    clip = ed.doc["timeline"]["tracks"][0]["clips"][0]["id"]
    mid = (target["start"] + target["end"]) // 2
    ed.do(op="clip.trim", clip_id=clip, edge="start", time=tb.snap_to_frame(mid, tb.parse_rate("30")))
    cue = project_cues(ed.doc)[0]
    texts = [w["text"] for w in cue["words"]]
    assert target["text"] not in texts and cue["cut_words"] >= 1 and cue["partial"]


def test_same_media_twice_projects_twice():
    doc, cset = doc_with_captions()
    ed = montage(doc, cset, [(0, 0, 6), (10, 0, 6)])
    cues = project_cues(ed.doc)
    firsts = [c for c in cues if c["segment_id"] == cset["segments"][0]["id"]]
    assert len(firsts) == 2 and firsts[1]["start"] - firsts[0]["start"] == 10 * SEC


def test_hidden_track_and_other_media_do_not_project():
    doc, cset = doc_with_captions()
    ed = montage(doc, cset, [(0, 0, 10)])
    track = ed.doc["timeline"]["tracks"][0]["id"]
    ed.do(op="track.update", track_id=track, hidden=True)
    assert project_cues(ed.doc) == []


# ---- Edición reversible -----------------------------------------------------------------------------


def test_edit_text_keeps_timing_of_unchanged_words_and_clears_doubt():
    doc, cset = doc_with_captions()
    cset["segments"][0]["words"][2]["uncertain"] = True  # «todos.» es dudosa; se reemplaza por «todas»
    ed = montage(doc, cset, [(0, 0, 30)])
    seg = cset["segments"][0]
    sid = seg["id"]
    r = ed.do(op="caption.edit_text", set_id=cset["id"], segment_id=sid, text="Hola a todas")
    words_ = ed.doc["captions"][0]["segments"][0]["words"]
    assert [w["text"] for w in words_] == ["Hola", "a", "todas"]
    assert words_[0]["start"] == seg["words"][0]["start"] and words_[1]["start"] == seg["words"][1]["start"]
    assert "uncertain" not in words_[2], "la palabra que el usuario escribió ya no es dudosa"
    assert r.label.startswith("Editar subtítulo")
    assert len(r.patch) == 1 and r.patch[0]["path"].startswith("/captions/0/segments/0"), (
        "parche mínimo, no todo el conjunto"
    )
    ed.undo()
    assert ed.doc["captions"][0]["segments"][0]["words"] == seg["words"]


def test_edit_text_with_more_words_spreads_time_inside_the_span():
    doc, cset = doc_with_captions("uno dos tres cuatro")
    ed = montage(doc, cset, [(0, 0, 30)])
    seg = cset["segments"][0]
    ed.do(op="caption.edit_text", set_id=cset["id"], segment_id=seg["id"], text="uno dos tres y medio cuatro")
    new = ed.doc["captions"][0]["segments"][0]["words"]
    assert [w["text"] for w in new] == ["uno", "dos", "tres", "y", "medio", "cuatro"]
    assert all(a["end"] <= b["start"] + 1 for a, b in zip(new, new[1:], strict=False))
    assert new[0]["start"] == seg["words"][0]["start"] and new[-1]["end"] >= seg["words"][-1]["end"] - 1
    with pytest.raises(VeditError):
        ed.do(op="caption.edit_text", set_id=cset["id"], segment_id=seg["id"], text="   ")


def test_split_merge_delete_and_undo_everything():
    doc, cset = doc_with_captions("uno dos tres cuatro cinco seis")
    ed = montage(doc, cset, [(0, 0, 30)])
    before = copy.deepcopy(ed.doc)
    sid, setid = cset["segments"][0]["id"], cset["id"]
    ed.do(op="caption.split", set_id=setid, segment_id=sid, index=3)
    segs = ed.doc["captions"][0]["segments"]
    assert [len(s["words"]) for s in segs] == [3, 3]
    ed.do(op="caption.word", set_id=setid, segment_id=segs[1]["id"], word_id=segs[1]["words"][0]["id"], emphasis=True)
    assert ed.doc["captions"][0]["segments"][1]["words"][0]["emphasis"] is True
    ed.do(op="caption.merge", set_id=setid, segment_id=sid)
    assert len(ed.doc["captions"][0]["segments"]) == 1
    ed.do(op="caption.delete", set_id=setid, segment_id=sid)
    assert ed.doc["captions"][0]["segments"] == []
    while ed.history[3:]:
        ed.undo()
    assert ed.doc["captions"] == before["captions"]
    with pytest.raises(VeditError):
        ed.do(op="caption.split", set_id=setid, segment_id=sid, index=0)


def test_cue_timing_in_timeline_follows_the_clip():
    doc, cset = doc_with_captions()
    ed = montage(doc, cset, [(5, 0, 30)])
    cue = project_cues(ed.doc)[0]
    ed.do(op="caption.cue_timing", cue_id=cue["id"], end=cue["end"] + SEC // 2)
    moved = project_cues(ed.doc)[0]
    assert (
        moved["end"] == tb.snap_to_frame(cue["end"] + SEC // 2, tb.parse_rate("30")) and moved["start"] == cue["start"]
    )
    clip = ed.doc["timeline"]["tracks"][0]["clips"][0]["id"]
    ed.do(op="clip.move", clip_id=clip, start=9 * SEC)
    again = project_cues(ed.doc)[0]
    assert again["end"] - again["start"] == moved["end"] - moved["start"], "el ajuste manual viaja con el contenido"
    with pytest.raises(VeditError):
        ed.do(op="caption.cue_timing", cue_id=cue["id"], start=again["end"], end=again["start"])


def test_global_shift_and_resegment():
    doc, cset = doc_with_captions()
    ed = montage(doc, cset, [(0, 0, 30)])
    first = cset["segments"][0]["words"][0]["start"]
    ed.do(op="caption.shift", set_id=cset["id"], delta=SEC // 5)
    assert ed.doc["captions"][0]["segments"][0]["words"][0]["start"] == first + SEC // 5
    with pytest.raises(VeditError):
        ed.do(op="caption.shift", set_id=cset["id"], delta=-10 * SEC)
    ed.do(op="caption.resegment", set_id=cset["id"])
    flat = [w["text"] for s in ed.doc["captions"][0]["segments"] for w in s["words"]]
    assert flat == [w["text"] for s in cset["segments"] for w in s["words"]]


def test_set_replace_keeps_id_and_remove():
    doc, cset = doc_with_captions()
    ed = montage(doc, cset, [(0, 0, 30)])
    other = build_set(transcript("otra cosa distinta"), "m1", _ids())
    r = ed.do(op="captions.set", set=other)
    assert len(ed.doc["captions"]) == 1 and ed.doc["captions"][0]["id"] == cset["id"] and r.info["set_id"] == cset["id"]
    ed.do(op="captions.remove", set_id=cset["id"])
    assert ed.doc["captions"] == []


def test_style_op_validates_and_is_undoable():
    doc, cset = doc_with_captions()
    ed = montage(doc, cset, [(0, 0, 30)])
    ed.do(op="caption.style", style={"font": "Anton", "size": 8, "mode": "word", "name": "Mío"})
    assert ed.doc["caption_style"]["mode"] == "word" and ed.doc["caption_style"]["color"] == "#FFFFFF"
    for bad in ({"size": 99}, {"color": "rojo"}, {"mode": "cantar"}, {"inventado": 1}):
        with pytest.raises(VeditError) as exc:
            ed.do(op="caption.style", style=bad)
        assert exc.value.code == "captions.bad_style"
    ed.undo()
    assert "caption_style" not in ed.doc


def test_semantic_validation_rejects_broken_captions():
    doc, cset = doc_with_captions()
    ed = montage(doc, cset, [(0, 0, 30)])
    broken = copy.deepcopy(ed.doc)
    broken["captions"][0]["segments"][0]["words"][0]["end"] = 0
    with pytest.raises(VeditError):
        validate_semantics(broken)
    broken = copy.deepcopy(ed.doc)
    broken["captions"][0]["media_id"] = "nope"
    with pytest.raises(VeditError):
        validate_semantics(broken)


# ---- Formatos y estilos -------------------------------------------------------------------------------


def test_srt_vtt_ass_roundtrip_matches_cues():
    doc, cset = doc_with_captions()
    ed = montage(doc, cset, [(3, 0, 30)])
    cues = project_cues(ed.doc)
    style = normalize_style(None)
    for parsed in (
        parse_srt(to_srt(cues, style)),
        parse_vtt(to_vtt(cues, style)),
        parse_ass(to_ass(cues, style, 1280, 720)),
    ):
        assert len(parsed) == len(cues)
        for p, c in zip(parsed, cues, strict=True):
            assert abs(p["start_ms"] - c["start"] * 1000 / tb.FLICKS_PER_SECOND) <= 10
            assert abs(p["end_ms"] - c["end"] * 1000 / tb.FLICKS_PER_SECOND) <= 10
            assert " ".join(p["text"].split()) == c["text"]


def test_srt_vtt_escape_and_wrap():
    cue = {
        "id": "c",
        "set_id": "s",
        "segment_id": "g",
        "start": 0,
        "end": 2 * SEC,
        "text": "Una frase bastante larga que debe repartirse en dos líneas < & >",
        "words": [{"id": "w", "text": "x", "start": 0, "end": SEC}],
    }
    srt = to_srt([cue], normalize_style({"max_chars": 40}))
    assert all(len(line) <= 40 for line in srt.splitlines()[2:]) and srt.startswith("1\n00:00:00,000 --> 00:00:02,000")
    vtt = to_vtt([cue], normalize_style({"max_chars": 40}))
    assert "&lt;" in vtt and "&amp;" in vtt and vtt.startswith("WEBVTT")


def test_ass_modes_events_and_colors():
    doc, cset = doc_with_captions("uno dos tres cuatro")
    ed = montage(doc, cset, [(0, 0, 30)])
    cues = project_cues(ed.doc)
    n = len(cues[0]["words"])
    conv = to_ass(cues, normalize_style({"mode": "conventional"}), 1920, 1080)
    hl = to_ass(
        cues, normalize_style({"mode": "highlight", "highlight_color": "#FF0000", "uppercase": True}), 1920, 1080
    )
    word = to_ass(cues, normalize_style({"mode": "word", "animation_in": "pop"}), 1920, 1080)
    assert conv.count("Dialogue:") == 1 and hl.count("Dialogue:") == n and word.count("Dialogue:") == n
    assert "PlayResX: 1920" in conv and "PlayResY: 1080" in conv
    assert "\\1c&H0000FF&" in hl and "UNO" in hl  # rojo en BGR y mayúsculas
    assert "\\t(0,140" in word
    style_line = next(ln for ln in conv.splitlines() if ln.startswith("Style:"))
    assert style_line.split(",")[1] == "Montserrat" and style_line.split(",")[2] == "56"  # 5,2 % de 1080
    box = to_ass(cues, normalize_style({"box": True, "box_opacity": 0.5}), 1920, 1080)
    assert ",3," in next(ln for ln in box.splitlines() if ln.startswith("Style:"))  # BorderStyle 3 = caja


def test_ass_emphasis_word_gets_highlight_color():
    doc, cset = doc_with_captions("uno dos tres")
    ed = montage(doc, cset, [(0, 0, 30)])
    seg = cset["segments"][0]
    ed.do(op="caption.word", set_id=cset["id"], segment_id=seg["id"], word_id=seg["words"][1]["id"], emphasis=True)
    ass = to_ass(project_cues(ed.doc), normalize_style({"highlight_color": "#00FF00"}), 1280, 720)
    assert "{\\1c&H00FF00&}dos{\\1c&HFFFFFF&}" in ass


def test_presets_fonts_and_wrapping(root):
    presets = load_presets(root / "config" / "caption-styles", root / "config" / "caption-styles" / "user")
    assert {p["id"] for p in presets} == {
        "clasico",
        "creador-resaltado",
        "palabra-por-palabra",
        "caja-oscura",
        "minimalista",
    }
    families = {f["family"] for f in list_fonts(root / "assets" / "fonts")}
    for p in presets:
        assert p["style"]["font"] in families, f"{p['id']} usa una fuente que no está instalada"
    assert wrap_lines("corto", 42) == ["corto"]
    two = wrap_lines("esta es una frase de prueba que necesita dos líneas para mostrarse bien", 42)
    assert len(two) == 2 and all(len(x) <= 42 for x in two) and abs(len(two[0]) - len(two[1])) < 15
    index = json.loads((root / "assets" / "fonts" / "fonts.json").read_text(encoding="utf-8-sig"))
    assert all(r["license"] in ("OFL-1.1", "Apache-2.0") for r in index)


# ---- Validación -------------------------------------------------------------------------------------


def test_validator_flags_each_problem_with_constructed_cases():
    style = normalize_style(None)
    base = lambda **kw: {  # noqa: E731
        "id": kw.get("id", "c1"),
        "set_id": "s",
        "segment_id": "g",
        "start": kw.get("start", 0),
        "end": kw.get("end", 2 * SEC),
        "text": kw.get("text", "Hola a todos"),
        "uncertain": kw.get("uncertain", False),
        "cut_words": kw.get("cut", 0),
        "partial": False,
        "words": kw.get(
            "words",
            [
                {"id": "w", "text": "Hola", "start": 0, "end": SEC // 2},
                {"id": "w2", "text": "todos", "start": SEC // 2, "end": SEC},
            ],
        ),
    }

    def codes(cues, st=style, w=1920, h=1080):
        return {i["code"] for i in validate_cues(cues, st, w, h, FRAME)["issues"]}

    assert codes([base()]) == set() or codes([base()]) <= {"lingers"}
    assert "early" in codes([base(start=0, words=[{"id": "w", "text": "Hola", "start": SEC, "end": 2 * SEC}])])
    assert "late" in codes([base(start=SEC, words=[{"id": "w", "text": "Hola", "start": 0, "end": SEC}], end=3 * SEC)])
    assert "lingers" in codes([base(end=4 * SEC)])
    assert "too_short" in codes([base(end=SEC // 3, words=[{"id": "w", "text": "Hola", "start": 0, "end": SEC // 3}])])
    assert "fast_reading" in codes(
        [base(text="x" * 60, end=SEC, words=[{"id": "w", "text": "x", "start": 0, "end": SEC}])]
    )
    assert "too_long" in codes([base(text="palabra " * 30)])
    # En modo «palabra por palabra» solo se ve una palabra a la vez: no es un problema de longitud.
    assert "too_long" not in codes([base(text="palabra " * 30)], normalize_style({"mode": "word"}))
    assert "overlap" in codes([base(end=3 * SEC), base(id="c2", start=2 * SEC, end=4 * SEC)])
    assert "cut_words" in codes([base(cut=1)])
    assert "uncertain" in codes(
        [base(uncertain=True, words=[{"id": "w", "text": "Hola", "start": 0, "end": SEC, "uncertain": True}])]
    )
    # Estilo
    assert "small_text" in codes([base()], normalize_style({"size": 2.5}))
    assert "low_contrast" in codes([base()], normalize_style({"outline": 0, "shadow": 0}))
    assert "outside_safe_area" in codes([base()], normalize_style({"margin_v": 1, "safe_area": 10}))
    assert "outside_safe_area" in codes(
        [base(text="A" * 40)], normalize_style({"size": 9, "uppercase": True, "max_chars": 80}), 1080, 1920
    )
    assert "platform_ui" in codes([base()], normalize_style({"margin_v": 6}), 1080, 1920)


def _ass_lines(ass: str) -> list[str]:
    """Líneas visibles de cada evento (sin etiquetas de estilo), partidas por los saltos \\N."""
    texts = [ln.split(",", 9)[9] for ln in ass.splitlines() if ln.startswith("Dialogue:")]
    return [line for t in texts for line in re.sub(r"\{[^}]*\}", "", t).split("\\N")]


def test_a_vertical_canvas_keeps_the_subtitles_inside_the_frame():
    # Caso del usuario (2026-10-27): proyecto 1080×1920 en mayúsculas. La letra era el 5,2 % de la ALTURA (100 px) y las
    # líneas se repartían a 42 caracteres: se salían por los lados del vídeo, en la vista previa y al exportar.
    text = "neta el remnant es un juegazo tengo que decirlo para mí aunque sea un poco difícil"
    doc, cset = doc_with_captions(text)
    cset["segments"] = [{"id": "s1", "words": [w for s in cset["segments"] for w in s["words"]]}]
    ed = montage(doc, cset, [(0, 0, 30)])
    cues = project_cues(ed.doc)
    style = normalize_style({"uppercase": True})
    vertical = to_ass(cues, style, 1080, 1920)
    size = int(next(ln for ln in vertical.splitlines() if ln.startswith("Style:")).split(",")[2])
    assert size == 56, "la letra se mide sobre el lado corto, como en 1920×1080"
    usable = 1080 * (1 - 2 * style["margin_h"] / 100)
    lines = _ass_lines(vertical)
    assert len(lines) >= 3
    assert all(len(line) * size * UPPER_WIDTH_RATIO <= usable for line in lines), lines
    assert " ".join(lines) == text.upper(), "no se pierde ni se cambia texto al repartirlo"
    # En horizontal no cambia nada: mismo tamaño y el reparto de siempre en 2 líneas de hasta 42.
    land = to_ass(cues, normalize_style(None), 1920, 1080)
    assert next(ln for ln in land.splitlines() if ln.startswith("Style:")).split(",")[2] == "56"
    assert _ass_lines(land) == wrap_lines(text, 42, 2)


def test_the_line_length_fits_the_canvas():
    style = normalize_style(None)
    assert fit_style(style, 1920, 1080)["max_chars"] == 42  # cabe más: manda el estilo
    assert fit_style(style, 1080, 1920)["max_chars"] == 28  # vertical: lo que cabe entre los márgenes
    assert fit_style(normalize_style({"uppercase": True}), 1080, 1920)["max_chars"] == 23
    assert font_px(style, 1080, 1920) == font_px(style, 1920, 1080) == pytest.approx(56.16)


def test_in_vertical_the_quality_check_and_autofix_use_the_line_that_fits():
    doc, cset = doc_with_captions("uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece")
    cset["segments"] = [{"id": "gx", "words": [w for s in cset["segments"] for w in s["words"]]}]
    ed = montage(doc, cset, [(0, 0, 30)])
    ed.doc["settings"].update(width=1080, height=1920)  # proyecto vertical
    style = normalize_style({"uppercase": True})
    ed.do(op="caption.style", style=style)
    cues = project_cues(ed.doc)
    # 68 caracteres caben en 2 líneas de 42 (horizontal), pero no en 2 de 23 (vertical).
    assert not any(i["code"] == "too_long" for i in validate_cues(cues, style, 1920, 1080, FRAME)["issues"])
    report = validate_cues(cues, style, 1080, 1920, FRAME)
    assert any(i["code"] == "too_long" and "líneas de 23" in i["message"] for i in report["issues"])
    assert not any("no caben dentro de los márgenes" in i["message"] for i in report["issues"])
    ed.do(op="captions.autofix")
    after = project_cues(ed.doc)
    assert len(after) >= 2 and not any(i["code"] == "too_long" for i in validate_cues(after, style, 1080, 1920, FRAME)["issues"])


def test_validator_counts_and_autofix_resolves_fixable_problems():
    doc, cset = doc_with_captions("uno dos tres cuatro cinco seis siete ocho nueve diez " * 3)
    # Un único subtítulo gigante: demasiado largo.
    one = {"id": "gx", "words": [w for s in cset["segments"] for w in s["words"]]}
    cset["segments"] = [one]
    ed = montage(doc, cset, [(0, 0, 30)])
    style = normalize_style(None)
    rep = validate_cues(project_cues(ed.doc), style, 1280, 720, FRAME)
    assert rep["counts"]["error"] >= 1 and any(i["code"] == "too_long" for i in rep["issues"])
    r = ed.do(op="captions.autofix")
    assert r.info["fixed"] >= 1
    after = validate_cues(project_cues(ed.doc), style, 1280, 720, FRAME)
    assert not any(i["code"] == "too_long" for i in after["issues"])
    flat = [w["text"] for s in ed.doc["captions"][0]["segments"] for w in s["words"]]
    assert flat == [w["text"] for w in one["words"]], "autofix no cambia el texto"
    with pytest.raises(VeditError) as exc:
        ed.do(op="captions.autofix")
    assert exc.value.code == "timeline.no_change"
    ed.undo()
    assert len(ed.doc["captions"][0]["segments"]) == 1


def test_autofix_trims_overlaps_and_extends_short_cues():
    doc, cset = doc_with_captions("hola mundo bonito y azul")
    seg = cset["segments"][0]
    mid = len(seg["words"]) // 2
    a = {"id": "a", "words": seg["words"][:mid]}
    b = {"id": "b", "words": seg["words"][mid:]}
    a["end"] = b["words"][0]["start"] + SEC  # se solapa 1 s con el siguiente
    cset["segments"] = [a, b]
    ed = montage(doc, cset, [(0, 0, 30)])
    cues = project_cues(ed.doc)
    assert validate_cues(cues, normalize_style(None), 1280, 720, FRAME)["counts"]["error"] >= 1
    ed.do(op="captions.autofix")
    cues = project_cues(ed.doc)
    assert cues[0]["end"] <= cues[1]["start"] - FRAME + 1
    assert not any(
        i["code"] == "overlap" for i in validate_cues(cues, normalize_style(None), 1280, 720, FRAME)["issues"]
    )
