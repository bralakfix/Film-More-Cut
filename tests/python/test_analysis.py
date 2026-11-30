"""Detectores deterministas y planificador (Fase 4): transcripciones construidas con tiempos conocidos."""

from __future__ import annotations

from fractions import Fraction

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from vedit_ai.analysis import AnalysisConfig, FrameGrid, from_words, parse_silencedetect
from vedit_ai.analysis.detectors import detect_word_candidates
from vedit_ai.planner import build_plan, plan_problems
from vedit_core import timebase as tb
from vedit_core.errors import VeditError

F = tb.FLICKS_PER_SECOND
GRID = FrameGrid(Fraction(30))
FRAME = GRID.frame


def sec(x: float) -> int:
    return tb.seconds_to_flicks(Fraction(str(x)))


def zones(*pairs):
    return [(sec(a), sec(b)) for a, b in pairs]


# Texto con todos los fenómenos, en tiempos conocidos (s)
WORDS = [
    ("Hola,", 2.0, 2.4),  # 0   (silencio inicial de 2 s)
    ("este,", 2.5, 3.1),  # 1   muletilla: coma + pausa + larga
    ("bienvenidos", 3.2, 3.9),  # 2
    ("a", 3.95, 4.05),  # 3
    ("el", 4.1, 4.3),  # 4   repetición inmediata
    ("el", 4.35, 4.55),  # 5
    ("canal.", 4.6, 5.1),  # 6   fin de frase; sigue una pausa de 2 s
    ("Hoy", 7.1, 7.3),  # 7   falso arranque: «Hoy vamos a ver» se reinicia
    ("vamos", 7.35, 7.6),  # 8
    ("a", 7.65, 7.7),  # 9
    ("ver", 7.75, 7.95),  # 10
    ("Hoy", 8.5, 8.7),  # 11
    ("vamos", 8.75, 9.0),  # 12
    ("a", 9.05, 9.1),  # 13
    ("explicar", 9.15, 9.7),  # 14
    ("este", 9.75, 9.95),  # 15  demostrativo: no debe marcarse
    ("video", 10.0, 10.5),  # 16
    ("¿verdad?", 10.55, 11.0),  # 17  pregunta; sigue una pausa expresiva de 1,6 s
    ("Pues", 12.6, 12.8),  # 18
    ("muy", 12.85, 13.0),  # 19  énfasis «muy muy»
    ("muy", 13.05, 13.2),  # 20
    ("bien.", 13.25, 13.8),  # 21
]
SILENCES = zones((0, 2.0), (5.1, 7.1), (7.95, 8.5), (11.0, 12.6), (13.8, 16.0))
DURATION = sec(16.0)


@pytest.fixture
def tr():
    return from_words("m1", DURATION, WORDS)


def test_fillers_distinguish_muletilla_from_demonstrativo(tr):
    cands = detect_word_candidates(tr, AnalysisConfig())
    fillers = {c.first: c for c in cands if c.category == "filler"}
    assert 1 in fillers and fillers[1].confidence >= 0.8  # «este,» con coma, pausa y duración
    assert 15 not in fillers  # «este video»: demostrativo
    assert 18 not in fillers  # «Pues» sin coma ni pausa no se toca


def test_fillers_the_memory_says_to_keep_are_not_proposed(tr):
    kept = AnalysisConfig.from_dict({"keep_fillers": ["este"]})
    assert 1 not in {c.first for c in detect_word_candidates(tr, kept) if c.category == "filler"}
    assert kept.to_dict()["keep_fillers"] == ["este"]  # viaja por el trabajo como lista JSON
    assert AnalysisConfig.from_dict(kept.to_dict()).keep_fillers == ("este",)


def test_immediate_repetition_removes_the_first_attempt(tr):
    c = next(c for c in detect_word_candidates(tr, AnalysisConfig()) if c.category == "repetition" and c.first == 4)
    assert (c.first, c.last) == (4, 4) and c.confidence >= 0.85  # «el el»: tartamudeo de palabra funcional


def test_emphatic_repetition_gets_low_confidence(tr):
    c = next(c for c in detect_word_candidates(tr, AnalysisConfig()) if c.first == 19)
    assert c.category == "repetition" and c.confidence < 0.6  # «muy muy» suele ser intencional


def test_false_start_keeps_the_final_version(tr):
    c = next(c for c in detect_word_candidates(tr, AnalysisConfig()) if c.category == "false_start")
    assert (c.first, c.last) == (7, 10)  # «Hoy vamos a ver» se descarta, «Hoy vamos a explicar» se conserva
    assert c.confidence >= 0.7


def test_two_words_without_hesitation_are_not_a_false_start():
    tr = from_words(
        "m",
        sec(8),
        [
            ("En", 0.0, 0.1),
            ("la", 0.15, 0.25),
            ("casa", 0.3, 0.7),
            ("en", 0.72, 0.8),
            ("la", 0.85, 0.95),
            ("calle.", 1.0, 1.5),
        ],
    )
    assert detect_word_candidates(tr, AnalysisConfig()) == []


def test_detectors_can_be_switched_off(tr):
    cfg = AnalysisConfig.from_dict({"fillers": False, "repetitions": False, "false_starts": False})
    assert detect_word_candidates(tr, cfg) == []


def test_uncertain_words_lower_confidence():
    base = [("Eh", 0.0, 0.3), ("hola.", 0.4, 0.9)]
    sure = detect_word_candidates(from_words("m", sec(2), base), AnalysisConfig())[0]
    doubtful = detect_word_candidates(from_words("m", sec(2), [("Eh", 0.0, 0.3, True), base[1]]), AnalysisConfig())[0]
    assert doubtful.confidence == pytest.approx(sure.confidence - 0.15)


def build(tr, silences=SILENCES, **cfg):
    return build_plan(tr, AnalysisConfig.from_dict(cfg), GRID, silences=silences, project_id="p", project_version=3)


def ops_by_word(plan):
    return {(o["params"].get("first_word"), o["category"]): o for o in plan["operations"]}


def test_plan_has_reason_confidence_origin_and_source_reference(tr):
    plan = build(tr)
    assert plan["operations"] and plan["media_id"] == "m1"
    for o in plan["operations"]:
        assert o["reason"] and 0 <= o["confidence"] <= 1
        assert o["origin"] == "ai_suggested" and o["status"] == "proposed"
        ref = o["source_ref"]
        assert ref["media_id"] == "m1" and 0 <= ref["start"] < ref["end"] <= DURATION
        assert ref["start"] % FRAME == 0 and ref["end"] % FRAME == 0  # sobre la rejilla de fotogramas
    assert plan_problems(plan, tr, FRAME) == []


def test_no_cut_lands_inside_a_word_that_is_kept(tr):
    plan = build(tr)
    removed = {
        i
        for o in plan["operations"]
        for i in range(o["params"].get("first_word", 0), o["params"].get("last_word", -1) + 1)
    }
    for o in plan["operations"]:
        s, e = o["source_ref"]["start"], o["source_ref"]["end"]
        for w in tr.words:
            if w.index in removed:
                continue
            assert not (w.start < s < w.end) and not (w.start < e < w.end), (o["id"], w.text)


def test_long_pause_is_shortened_leaving_a_natural_beat():
    tr = from_words("m", sec(6), [("Hola a todos.", 0.0, 1.0), ("Adiós.", 3.0, 3.6)])
    plan = build(tr, silences=zones((1.0, 3.0)), min_confidence=0.3)
    (pause,) = plan["operations"]
    s, e = pause["source_ref"]["start"], pause["source_ref"]["end"]
    assert sec(1.0) < s and e < sec(3.0)  # dentro del hueco entre frases
    assert abs((sec(2.0) - (e - s)) - sec(0.45)) <= 3 * FRAME  # entre frases queda una pausa natural de ~0,45 s
    assert pause["confidence"] >= 0.8 and not pause["params"]["needs_review"]


def test_pause_around_removed_words_leaves_one_natural_beat_in_total(tr):
    plan = build(tr)
    removed = sum(
        o["source_ref"]["end"] - o["source_ref"]["start"]
        for o in plan["operations"]
        if sec(5.1) <= o["source_ref"]["start"] < sec(8.5)
    )
    gap = sec(8.5) - sec(5.1) - sum(w.duration for w in tr.words[7:11])  # silencio total entre «canal.» y el reinicio
    assert abs((gap - (removed - sum(w.duration for w in tr.words[7:11]))) - sec(0.45)) <= 6 * FRAME


def test_leading_silence_is_trimmed_but_keeps_a_beat(tr):
    plan = build(tr)
    lead = next(o for o in plan["operations"] if o["params"]["kind"] == "inicio")
    assert lead["source_ref"]["start"] == 0
    assert abs(sec(2.0) - lead["source_ref"]["end"] - sec(0.25)) <= 2 * FRAME


def test_expressive_pause_after_a_question_goes_to_review(tr):
    plan = build(tr)
    pause = next(o for o in plan["operations"] if o["category"] == "silence" and sec(11.0) <= o["source_ref"]["start"])
    assert pause["confidence"] < 0.6 and pause["params"]["needs_review"]
    assert any("intencional" in n for n in pause["params"]["notes"])


def test_short_pauses_are_never_touched():
    tr = from_words("m", sec(5), [("Hola", 0.0, 0.4), ("a", 0.9, 1.0), ("todos.", 1.7, 2.2), ("Ya", 3.0, 3.2)])
    # Pausas de 0,5 s, 0,7 s y 0,8 s (esta última entre frases, justo en el mínimo)
    plan = build(tr, silences=zones((0.4, 0.9), (1.0, 1.7), (2.2, 3.0)))
    silence = [o for o in plan["operations"] if o["category"] == "silence"]
    for o in silence:
        assert o["source_ref"]["start"] >= sec(2.2) or o["source_ref"]["end"] > sec(3.0)
    assert not any(sec(0.4) <= o["source_ref"]["start"] < sec(1.7) for o in silence)
    for o in plan["operations"]:
        assert o["source_ref"]["end"] - o["source_ref"]["start"] >= 2 * FRAME


def test_pause_without_audio_confirmation_is_not_proposed_or_is_less_confident(tr):
    with_audio = build(tr)
    no_zones = build(tr, silences=[])  # el audio dice que no hay silencio: ruido de fondo
    assert not any(o["category"] == "silence" for o in no_zones["operations"])
    unconfirmed = build(tr, silences=None)  # sin análisis de audio: se usan solo los tiempos de la transcripción
    pause_a = next(
        o for o in with_audio["operations"] if o["category"] == "silence" and o["source_ref"]["start"] > sec(5.1)
    )
    pause_b = next(
        o for o in unconfirmed["operations"] if o["category"] == "silence" and o["source_ref"]["start"] > sec(5.1)
    )
    assert pause_b["confidence"] < pause_a["confidence"]


def test_pause_next_to_a_filler_is_computed_without_the_filler():
    words = [("Mira.", 0.0, 0.4), ("Eh", 1.2, 1.5), ("listo.", 2.3, 2.8)]
    tr = from_words("m", sec(3), words)
    plan = build(tr, silences=zones((0.4, 1.2), (1.5, 2.3)))
    filler = next(o for o in plan["operations"] if o["category"] == "filler")
    pauses = [o for o in plan["operations"] if o["category"] == "silence"]
    assert len(pauses) == 2 and all(filler["id"] in p["depends_on"] for p in pauses)
    kept = sec(2.3) - sec(0.4) - sum(o["source_ref"]["end"] - o["source_ref"]["start"] for o in plan["operations"])
    assert abs(kept - sec(0.45) - (sec(1.5) - sec(1.2))) <= 4 * FRAME or kept <= sec(0.6)
    assert plan_problems(plan, tr, FRAME) == []


def test_presets_change_aggressiveness(tr):
    n = {p: len(build(tr, preset=p)["operations"]) for p in ("conservative", "balanced", "tight")}
    assert n["conservative"] <= n["balanced"] <= n["tight"]
    with pytest.raises(ValueError):
        AnalysisConfig.from_dict({"preset": "loco"})


def test_summary_counts_time_removed(tr):
    s = build(tr)["analysis"]["summary"]
    assert s["operations"] == len(build(tr)["operations"]) and s["removed_seconds"] > 3
    assert set(s["by_category"]) >= {"silence", "filler", "repetition", "false_start"}


def test_validator_detects_every_kind_of_defect(tr):
    good = build(tr)
    assert plan_problems(good, tr, FRAME) == []

    def with_op(**change):
        plan = {**good, "operations": [dict(o) for o in good["operations"]]}
        op = dict(plan["operations"][0])
        op.update(change)
        plan["operations"][0] = op
        return plan

    ref = good["operations"][0]["source_ref"]
    assert any("esquema" in p for p in plan_problems(with_op(reason=""), tr, FRAME))
    assert any("esquema" in p for p in plan_problems(with_op(confidence=1.5), tr, FRAME))
    assert any(
        "no es válido" in p for p in plan_problems(with_op(source_ref={**ref, "end": DURATION + 10 * F}), tr, FRAME)
    )
    assert any("no es válido" in p for p in plan_problems(with_op(source_ref={**ref, "end": ref["start"]}), tr, FRAME))
    assert any("depende" in p for p in plan_problems(with_op(depends_on=["nadie"]), tr, FRAME))
    cyc = with_op(depends_on=["op002"])
    cyc["operations"][1] = {**cyc["operations"][1], "depends_on": ["op001"]}
    assert any("ciclo" in p for p in plan_problems(cyc, tr, FRAME))
    overlap = with_op(source_ref={**ref, "end": good["operations"][1]["source_ref"]["end"]})
    assert any("se solapan" in p for p in plan_problems(overlap, tr, FRAME))
    # Un corte en mitad de «bienvenidos» (3,2–3,9 s) que se conserva
    inside = with_op(source_ref={"media_id": "m1", "start": sec(3.4), "end": sec(3.5)})
    assert any("cae dentro de la palabra" in p for p in plan_problems(inside, tr, FRAME))
    assert any("otro medio" in p for p in plan_problems(with_op(source_ref={**ref, "media_id": "x"}), tr, FRAME))
    assert any("no está disponible" in p for p in plan_problems(with_op(op="add_graphic"), tr, FRAME))
    with pytest.raises(VeditError):
        from vedit_ai.planner import ensure_valid

        ensure_valid(with_op(reason=""), tr, FRAME)


def test_whisper_loop_is_ignored_instead_of_cutting_real_speech():
    """Whisper puede repetir «que es lo» en bucle con palabras de ~30 ms sobre voz real: no es habla, no se corta."""
    words = [("Hoy", 0.0, 0.3), ("vamos", 0.4, 0.7)]
    t = 0.8
    for _ in range(10):  # «que es lo que es lo…» en tramos de 30 ms
        for w in ("que", "es", "lo"):
            words.append((w, t, t + 0.03))
            t += 0.035
    words += [("hoy", t + 3.0, t + 3.4), ("termina.", t + 3.5, t + 4.0)]
    tr = from_words("m", sec(t + 6), words)
    assert tr.suspect and {i for i in tr.suspect} >= set(range(2, 32))
    plan = build(tr, silences=None)
    for o in plan["operations"]:
        s, e = o["source_ref"]["start"], o["source_ref"]["end"]
        assert not (sec(0.8) < s < sec(t)) and not (sec(0.8) < e < sec(t)), "no debe cortar dentro del bucle"
    assert plan["analysis"]["warnings"] and "error del modelo de voz" in plan["analysis"]["warnings"][0]
    assert plan_problems(plan, tr, FRAME) == []


def test_real_speech_with_normal_repetitions_is_not_marked_suspect(tr):
    assert tr.suspect == set()
    emphasis = from_words("m", sec(5), [("no", 0.0, 0.3), ("no", 0.4, 0.7), ("no.", 0.8, 1.2)])
    assert emphasis.suspect == set()  # tres veces seguidas: énfasis, no bucle (el bucle exige 4+)


def test_parse_silencedetect_output():
    err = (
        "[silencedetect @ 0x1] silence_start: 0\n"
        "[silencedetect @ 0x1] silence_end: 2.001 | silence_duration: 2.001\n"
        "[silencedetect @ 0x1] silence_start: 15.5\n"
    )
    assert parse_silencedetect(err, 16.0) == [(0, sec(2.001)), (sec(15.5), sec(16.0))]
    assert parse_silencedetect(err) == [(0, sec(2.001))]


VOCAB = [
    "hola",
    "este,",
    "eh",
    "el",
    "casa",
    "vamos",
    "a",
    "ver",
    "o",
    "sea,",
    "muy",
    "bien.",
    "¿no?",
    "pues,",
    "video",
]


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    items=st.lists(st.tuples(st.sampled_from(VOCAB), st.integers(1, 80), st.integers(0, 250)), min_size=3, max_size=60),
    lead=st.integers(0, 300),
    fps=st.sampled_from([24, 25, 30, 60]),
    preset=st.sampled_from(["conservative", "balanced", "tight"]),
    confirmed=st.booleans(),
)
def test_plans_are_always_valid_on_random_transcripts(items, lead, fps, preset, confirmed):
    grid = FrameGrid(Fraction(fps))
    t, words = lead / 100, []
    for text, dur_cs, gap_cs in items:
        words.append((text, t, t + dur_cs / 100))
        t += dur_cs / 100 + gap_cs / 100
    duration = sec(t + 1.0)
    tr = from_words("m", duration, words)
    gaps = [(tr.words[i].end, tr.words[i + 1].start) for i in range(len(tr) - 1)]
    silences = [(0, tr.words[0].start), *gaps, (tr.words[-1].end, duration)] if confirmed else None
    plan = build_plan(tr, AnalysisConfig.from_dict({"preset": preset}), grid, silences=silences, project_id="p")
    assert plan_problems(plan, tr, grid.frame) == []


def test_a_filler_right_after_very_short_words_is_still_covered_by_its_cut():
    """Hallado por la prueba de propiedades (Fase 9b): con palabras de 10 ms al principio, el margen de la zona de silencio
    hacía elegir la zona ANTERIOR a la muletilla como final del corte y el cambio dejaba la palabra fuera."""
    grid = FrameGrid(Fraction(25))
    words = [("hola", 0.0, 0.01), ("hola", 0.01, 0.02), ("este,", 0.09, 0.13)]
    duration = sec(1.13)
    tr = from_words("m", duration, words)
    gaps = [(tr.words[i].end, tr.words[i + 1].start) for i in range(len(tr) - 1)]
    silences = [(0, tr.words[0].start), *gaps, (tr.words[-1].end, duration)]
    plan = build_plan(tr, AnalysisConfig.from_dict({"preset": "conservative"}), grid, silences=silences, project_id="p")
    assert plan_problems(plan, tr, grid.frame) == []
    op = plan["operations"][0]
    assert op["source_ref"]["start"] <= sec(0.09) and op["source_ref"]["end"] >= sec(0.13)


def test_a_repetition_that_cannot_be_cut_cleanly_on_the_frame_grid_is_not_proposed():
    """Hallado por la prueba de propiedades (Fase 10b): a 24 fps, una palabra de 50 ms pegada a otra de 10 ms no tiene
    ningún borde de fotograma que la quite sin cortar la vecina; el corte la dejaba cubierta solo 23 ms (menos de la
    mitad) y el plan no validaba. Ahora no se propone ese corte."""
    grid = FrameGrid(Fraction(24))
    words = [("hola", 0.0, 0.01), ("hola", 0.06, 0.11), ("hola", 0.11, 0.12)]
    tr = from_words("m", sec(1.12), words)
    plan = build_plan(tr, AnalysisConfig.from_dict({"preset": "conservative"}), grid, silences=None, project_id="p")
    assert plan_problems(plan, tr, grid.frame) == []
    removed = {w for op in plan["operations"] for w in op["params"].get("word_ids", [])}
    assert tr.words[1].id not in removed  # la de 50 ms se conserva entera en vez de quedar a medias
