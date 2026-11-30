"""Fase 7: de un comentario a una propuesta (intérprete por reglas, planificador, avisos y lotes)."""

import itertools
import subprocess

import pytest
from timeline_helpers import SEC, edit, make_doc

from vedit_ai.feedback import Planner, build_proposal, rules
from vedit_ai.feedback.intents import Interpretation
from vedit_core.errors import VeditError
from vedit_engine import comments
from vedit_engine.media import ffmpeg
from vedit_engine.timeline import apply_edit, apply_steps, edit_step, timeline_end


def caption_set(media_id, spec):
    n = itertools.count(1)
    segments = []
    for start, text in spec:
        words, t = [], start
        for tok in text.split():
            words.append(
                {
                    "id": f"w{next(n)}",
                    "text": tok,
                    "start": int(t * SEC),
                    "end": int((t + 0.3) * SEC),
                    "probability": 0.95,
                }
            )
            t += 0.35
        segments.append({"id": f"s{next(n)}", "words": words})
    return {
        "id": "set1",
        "media_id": media_id,
        "language": "es",
        "created_at": "2026-10-22T00:00:00+00:00",
        "source": {},
        "segments": segments,
    }


SPEC = [(0.5, "Hola mundo esto es una prueba"), (4.0, "Segundo texto aquí"), (6.0, "Tercera frase final")]


@pytest.fixture(scope="module")
def music(tmp_path_factory):
    path = tmp_path_factory.mktemp("p7") / "music.wav"
    subprocess.run(
        [
            str(ffmpeg.find_ffmpeg().ffmpeg),
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:sample_rate=48000:duration=8",
            "-ac",
            "2",
            str(path),
        ],
        check=True,
    )
    return path


@pytest.fixture
def project(media_files, music):
    """Video de 8 s con subtítulos y una pista de música debajo."""
    doc, ids = make_doc({"v": media_files["sync.mp4"], "m": music}, ["v", "m"])
    doc, v = edit(doc, op="clip.add", media_id=ids["v"], start=0, duration=8 * SEC)
    doc, m = edit(doc, op="track.add", kind="music")
    doc, mc = edit(doc, op="clip.add", media_id=ids["m"], start=0, duration=8 * SEC, track_id=m["track_id"])
    doc, _ = edit(doc, op="captions.set", set=caption_set(ids["v"], SPEC))
    return doc, v["clip_id"], mc["clip_id"], ids


def comment(text, t, type_="general", orphaned=False):
    return {"id": "c1", "text": text, "type": type_, "time": int(t * SEC), "orphaned": orphaned}


def propose(doc, text, t, type_="general", **kw):
    interp = rules.interpret(text, type_)
    assert interp is not None, text
    return build_proposal(Planner(doc, **kw), comment(text, t, type_), interp)


def applied(doc, proposal):
    result, new = apply_steps(doc, [edit_step(e) for e in proposal["ops"]], "x")
    return new


def clip_params(doc, clip_id):
    return next(c for t in doc["timeline"]["tracks"] for c in t["clips"] if c["id"] == clip_id).get("params") or {}


# ---- Intérprete por reglas -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "type_", "intent", "check"),
    [
        ("Acorta esta pausa", "general", "shorten_pause", {}),
        ("Hay demasiado silencio aquí", "general", "shorten_pause", {}),
        ("Quita esta frase", "general", "remove_phrase", {"scope": "sentence"}),
        (
            "Corta los últimos 3 segundos",
            "cut",
            "remove_phrase",
            {"scope": "seconds", "seconds": 3.0, "direction": "before"},
        ),
        ("Elimina 1,5 segundos", "general", "remove_phrase", {"scope": "seconds", "seconds": 1.5}),
        ("Baja la música", "audio", "volume", {"target": "music", "delta_db": -4.0}),
        ("Sube la voz 6 dB", "audio", "volume", {"target": "voice", "delta_db": 6.0}),
        ("La música está muy fuerte", "general", "volume", {"target": "music", "delta_db": -4.0}),
        ("Se oye mucho ruido", "audio", "denoise", {}),
        ("Se ve muy oscuro", "color", "color", {"adjust": "brighter"}),
        ("Más contraste por favor", "general", "color", {"adjust": "more_contrast"}),
        ("Hazlo más cálido", "color", "color", {"adjust": "warmer"}),
        ("El subtítulo debe decir «Bienvenidos a todos»", "captions", "caption_text", {"text": "Bienvenidos a todos"}),
        ('Pon un título con "Gran estreno"', "graphic", "add_graphic", {"template": "title", "text": "Gran estreno"}),
        (
            'Resalta "lo más importante"',
            "general",
            "add_graphic",
            {"template": "highlight", "text": "lo más importante"},
        ),
        ("Pon una transición de fundido a negro", "cut", "transition", {"kind": "fadeblack"}),
        ("Ponle un fundido de salida", "general", "fade", {"edge": "out"}),
        ("Hazlo más lento", "cut", "speed", {"factor": 0.75}),
        ("Acerca la imagen aquí", "general", "zoom", {}),
        ("Divide el clip aquí", "cut", "split", {}),
    ],
)
def test_rules_understand_common_comments(text, type_, intent, check):
    interp = rules.interpret(text, type_)
    assert interp is not None and interp.intent == intent, interp
    assert interp.source == "rules" and interp.confidence >= 0.6
    for key, value in check.items():
        assert interp.params.get(key) == value, (key, interp.params)


@pytest.mark.parametrize("text", ["Me encanta cómo quedó", "No sé, algo no cuadra", "Revisar después", ""])
def test_rules_do_not_invent_an_intent(text):
    assert rules.interpret(text, "general") is None


def test_the_comment_type_narrows_what_a_comment_can_mean():
    assert rules.interpret("Baja la música", "color") is None
    assert rules.interpret("Más brillo", "audio") is None


def test_incomplete_requests_ask_a_question_instead_of_guessing():
    caption = rules.interpret("Corrige este subtítulo, dice mal", "captions")
    assert caption.intent == "none" and "qué debe decir" in caption.question.lower()
    graphic = rules.interpret("Agrega un título aquí", "graphic")
    assert graphic.intent == "add_graphic" and graphic.question and graphic.confidence < 0.7
    volume = rules.interpret("Sube el volumen", "general")
    assert volume.params["target"] == "any" and volume.question


# ---- Planificador: cada intención produce operaciones válidas ----------------------------------------------------------------


def test_remove_the_sentence_under_the_playhead(project):
    doc, *_ = project
    p = propose(doc, "Quita esta frase", 1.0)
    assert p["status"] == "proposed" and p["ops"][0]["op"] == "timeline.remove_ranges"
    (r,) = p["ops"][0]["ranges"]
    assert abs(r["start"] / SEC - 0.5) < 0.1 and abs(r["end"] / SEC - 2.55) < 0.1  # de la primera a la última palabra
    new = applied(doc, p)
    assert timeline_end(doc) - timeline_end(new) == pytest.approx(r["end"] - r["start"], abs=SEC // 30)
    assert p["impact"]["removed_s"] == pytest.approx(2.05, abs=0.1)


def test_remove_seconds_in_each_direction(project):
    doc, *_ = project
    before = propose(doc, "Quita los últimos 2 segundos", 5.0)
    after = propose(doc, "Elimina los siguientes 2 segundos", 5.0)
    around = propose(doc, "Elimina 2 segundos", 5.0)
    spans = [
        (o["ops"][0]["ranges"][0]["start"] / SEC, o["ops"][0]["ranges"][0]["end"] / SEC)
        for o in (before, after, around)
    ]
    assert [tuple(round(x, 1) for x in s) for s in spans] == [(3.0, 5.0), (5.0, 7.0), (4.0, 6.0)]


def test_shorten_pause_keeps_a_short_pause(project):
    doc, *_ = project
    p = propose(doc, "Acorta esta pausa", 3.0, keep_pause_s=0.4)
    new = applied(doc, p)
    removed = (timeline_end(doc) - timeline_end(new)) / SEC
    assert 0.95 < removed < 1.2  # la pausa de ~1,45 s queda en ~0,4 s
    again = propose(new, "Acorta esta pausa", 2.7, keep_pause_s=0.4)
    assert again["status"] == "blocked" and "corta" in again["blocked_reason"].lower()


def test_pause_far_from_any_gap_is_blocked_with_a_reason(project):
    doc, *_ = project
    p = propose(doc, "Acorta esta pausa", 7.9)
    assert p["status"] == "blocked" and p["blocked_reason"]


def test_volume_targets_music_or_voice(project):
    doc, v, m, _ = project
    music = propose(doc, "Baja la música 6 dB", 3.0, "audio")
    assert [(o["op"], o["clip_id"], o["params"]) for o in music["ops"]] == [("clip.update", m, {"volume_db": -6.0})]
    assert clip_params(applied(doc, music), m)["volume_db"] == -6.0
    voice = propose(doc, "Sube la voz", 3.0, "audio")
    assert voice["ops"][0]["clip_id"] == v and voice["ops"][0]["params"]["volume_db"] == 4.0
    # los cambios se suman al volumen que el clip ya tiene
    doc2, _ = edit(doc, op="clip.update", clip_id=m, params={"volume_db": -10})
    assert propose(doc2, "Baja la música", 3.0, "audio")["ops"][0]["params"]["volume_db"] == -14.0


def test_volume_is_limited_and_never_pretends_to_change(project):
    doc, v, m, _ = project
    doc, _ = edit(doc, op="clip.update", clip_id=m, params={"volume_db": -60})
    p = propose(doc, "Baja la música", 3.0, "audio")
    assert p["status"] == "blocked" and "límite" in p["blocked_reason"]


def test_volume_without_target_asks_which_audio(project):
    doc, *_ = project
    p = propose(doc, "Sube el volumen", 3.0)
    assert p["flags"]["ambiguous"] and p["needs_confirmation"]
    assert any("varias pistas" in r.lower() or "principal" in r.lower() for r in p["confirm_reasons"])


def test_denoise_color_speed_zoom_fade(project):
    doc, v, m, _ = project
    assert propose(doc, "Se oye mucho ruido", 3.0, "audio")["ops"][0]["params"]["denoise_db"] == 12.0
    color = propose(doc, "Se ve muy oscuro", 3.0, "color")
    assert color["ops"][0]["params"]["color"] == {"exposure": 0.3}
    again = propose(applied(doc, color), "Se ve muy oscuro", 3.0, "color")
    assert again["ops"][0]["params"]["color"] == {"exposure": 0.6}  # se suma al ajuste existente
    speed = propose(doc, "Hazlo más lento", 3.0, "cut")
    new = applied(doc, speed)
    assert next(c for t in new["timeline"]["tracks"] for c in t["clips"] if c["id"] == v)["speed"] == {
        "num": 3,
        "den": 4,
    }
    assert propose(doc, "Acerca la imagen", 3.0)["ops"][0]["params"] == {"zoom": 1.3}
    fade = propose(doc, "Ponle un fundido de salida", 3.0)
    assert fade["ops"][0]["params"]["fade_out"] == SEC


def test_caption_text_correction(project):
    doc, *_ = project
    p = propose(doc, "El subtítulo debe decir «Hola a todos»", 1.0, "captions")
    assert p["ops"][0]["op"] == "caption.edit_text"
    new = applied(doc, p)
    texts = [c["text"] for c in __import__("vedit_engine.captions", fromlist=["project_cues"]).project_cues(new)]
    assert texts[0] == "Hola a todos"
    nothing = propose(doc, "El subtítulo debe decir «Hola mundo esto es una prueba»", 1.0, "captions")
    assert nothing["status"] == "blocked"  # el texto no cambia


def test_graphic_and_transition_and_split(project):
    doc, v, m, ids = project
    g = propose(doc, 'Pon un título con "Gran estreno"', 2.0, "graphic")
    new = applied(doc, g)
    clip = next(c for t in new["timeline"]["tracks"] if t["kind"] == "graphics" for c in t["clips"])
    assert (
        clip["origin"] == "ai_suggested"
        and clip["scene"]["nodes"][0]["text"] == "Gran estreno"
        and clip["timeline_start"] == 2 * SEC
    )
    s = propose(doc, "Divide el clip aquí", 3.0, "cut")
    assert s["ops"][0]["op"] == "clip.split" and len(s["ops"][0]["clip_ids"]) == 2
    assert s["flags"]["multi_track"] and s["needs_confirmation"]  # video y música a la vez
    # una transición necesita un corte entre dos clips pegados
    none = propose(doc, "Pon una transición", 3.0, "cut")
    assert none["status"] == "blocked"
    doc2, c2 = edit(doc, op="clip.split", clip_id=v, time=3 * SEC)
    ok = propose(doc2, "Pon un fundido cruzado", 3.1, "cut")
    assert ok["status"] == "proposed" and ok["ops"][0]["op"] == "transition.set"


def test_graphic_defaults_from_the_profile_are_applied_to_the_template(project):
    doc, *_ = project
    seen = {}

    def defaults(template, params):
        seen["template"] = template
        return {**params, "accent": "#ff0000"}

    p = propose(doc, 'Pon un rótulo con el nombre "Ada"', 1.0, "graphic", graphic_params=defaults)
    assert seen["template"] == "builtin.graphics.lower-third" and p["ops"][0]["template"]["params"] == {
        "name": "Ada",
        "accent": "#ff0000",
    }


# ---- Avisos y confirmación ---------------------------------------------------------------------------------------------------


def test_removing_a_lot_of_material_or_touching_several_tracks_needs_confirmation(project):
    doc, *_ = project
    long = propose(doc, "Quita esta frase", 1.0)
    assert long["flags"]["destructive"] and long["flags"]["multi_track"] and long["needs_confirmation"]
    assert any("Quita" in r for r in long["confirm_reasons"]) and any("pistas" in r for r in long["confirm_reasons"])
    tiny = propose(doc, "Elimina 1 segundos", 1.0)
    assert not tiny["flags"]["destructive"] and tiny["flags"]["multi_track"] and tiny["needs_confirmation"]
    only_video = apply_edit(doc, {"op": "track.remove", "track_id": doc["timeline"]["tracks"][0]["id"]})
    doc1 = __import__("vedit_core.jsonpatch", fromlist=["apply_patch"]).apply_patch(doc, only_video.patch)[0]
    one_track = propose(doc1, "Elimina 1 segundos", 1.0)
    assert not one_track["needs_confirmation"]  # corto y en una sola pista: se puede aplicar sin preguntar


def test_the_destructive_threshold_comes_from_the_profile(project):
    doc, *_ = project
    strict = propose(doc, "Elimina 1,5 segundos", 3.0, confirm_over_s=1.0)
    relaxed = propose(doc, "Elimina 1,5 segundos", 3.0, confirm_over_s=10.0)
    assert strict["flags"]["destructive"] and not relaxed["flags"]["destructive"]


def test_low_confidence_and_notes_are_ambiguous(project):
    doc, *_ = project
    weak = build_proposal(
        Planner(doc), comment("algo", 3.0), Interpretation("zoom", 0.4, "llm", "dudoso", params={"amount": 1.3})
    )
    assert (
        weak["flags"]["ambiguous"]
        and weak["needs_confirmation"]
        and "poca seguridad" in " ".join(weak["confirm_reasons"])
    )
    note = build_proposal(
        Planner(doc), comment("revisar", 3.0), Interpretation("none", 0.9, "llm", "", question="¿Qué quieres cambiar?")
    )
    assert note["status"] == "note" and note["ops"] == [] and not note["needs_confirmation"]


def test_an_orphaned_comment_cannot_be_applied(project):
    doc, *_ = project
    p = build_proposal(
        Planner(doc), comment("Quita esta frase", 1.0, orphaned=True), rules.interpret("Quita esta frase")
    )
    assert p["status"] == "blocked" and "ya no está" in p["blocked_reason"]


def test_locked_tracks_are_never_touched(project):
    doc, v, m, _ = project
    music_track = next(t["id"] for t in doc["timeline"]["tracks"] if t["kind"] == "music")
    doc, _ = edit(doc, op="track.update", track_id=music_track, locked=True)
    p = propose(doc, "Baja la música", 3.0, "audio")
    assert p["status"] == "blocked"


def test_a_failing_operation_blocks_instead_of_half_applying(project):
    doc, *_ = project
    p = build_proposal(
        Planner(doc),
        comment("x", 3.0),
        Interpretation("volume", 0.9, "llm", params={"target": "music", "delta_db": 4.0}),
    )
    assert p["status"] == "proposed"
    bad = build_proposal(
        Planner(doc),
        comment("x", 3.0),
        Interpretation(
            "remove_phrase", 0.9, "llm", params={"scope": "seconds", "seconds": 0.001, "direction": "after"}
        ),
    )
    assert bad["status"] == "blocked"


# ---- Lotes ------------------------------------------------------------------------------------------------------------------


def test_a_batch_is_one_undoable_operation_with_comment_status(project):
    from vedit_core.jsonpatch import apply_patch

    doc, v, m, _ = project
    doc, info = edit(doc, op="clip.split", clip_id=v, time=7 * SEC)  # para tener algo más que tocar
    cm = comments.add_comment(doc, 1, "Baja la música", "audio", 3 * SEC)
    doc, _ = apply_patch(doc, cm.patch)[0], None
    cid = doc["comments"][0]["id"]
    p1 = propose(doc, "Baja la música", 3.0, "audio")
    p2 = propose(doc, "Elimina 1 segundos", 3.0)
    steps = [edit_step(e) for e in p1["ops"] + p2["ops"]]
    steps.append(lambda d: comments.update_comment(d, cid, status="accepted", result="Aplicado"))
    result, final = apply_steps(doc, steps, "Aplicar 2 comentarios")
    assert timeline_end(final) < timeline_end(doc) and final["comments"][0]["status"] == "accepted"
    # el parche conjunto, aplicado de una vez, da el mismo documento y su inversa deshace TODO
    again, inverse = apply_patch(doc, result.patch)
    assert again == final
    restored, _ = apply_patch(again, inverse)
    assert restored == doc


def test_a_failing_step_changes_nothing(project):
    doc, v, m, _ = project
    good = propose(doc, "Baja la música", 3.0, "audio")["ops"]
    with pytest.raises(VeditError):
        apply_steps(
            doc,
            [edit_step(e) for e in good]
            + [edit_step({"op": "clip.update", "clip_id": "nadie", "params": {"volume_db": 1}})],
            "x",
        )
    assert clip_params(doc, m).get("volume_db") is None


def test_the_ui_lists_exactly_the_intents_the_planner_knows():
    import re
    from pathlib import Path

    from vedit_ai.feedback import INTENTS

    ts = (Path(__file__).resolve().parents[2] / "app" / "ui" / "src" / "api" / "phase7.ts").read_text(encoding="utf-8")
    block = ts[ts.index("INTENT_LABEL") :]
    assert set(re.findall(r"^\s+(\w+): '", block, re.M)) == set(INTENTS)


# ---- Quién habla en un subtítulo (informe del usuario, 2026-11-05) ---------------------------------------------------------


def labelled(doc, names=("Mariluz", "Ramon", "Leo")):
    """Los subtítulos de SPEC etiquetados con un hablante cada uno (como tras «Etiquetar los subtítulos»)."""
    from vedit_engine.captions.ops import with_speaker_colors

    cset = __import__("copy").deepcopy(doc["captions"][0])
    for seg, name in zip(cset["segments"], names, strict=True):
        for w in seg["words"]:
            w["speaker"] = name
    doc, _ = edit(doc, op="captions.set", set=with_speaker_colors(cset))
    return doc


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("aqui se etiqueto mal a los hablantes, se coloco a Mariluz cuando en realidad es Leonardo", "Leonardo"),
        ("El hablante correcto es Ramon", "Ramon"),
        ("Esto lo dice Leo, no Mariluz", "Leo"),
        ("El hablante no es Mariluz sino Ramon", "Ramon"),
    ],
)
def test_rules_understand_a_wrong_speaker(text, name):
    interp = rules.interpret(text, "general")
    assert interp is not None and interp.intent == "caption_speaker" and interp.params == {"speaker": name}, interp
    assert rules.interpret(text, "captions").intent == "caption_speaker"  # el tipo «Subtítulos» también lo admite


def test_a_wrong_label_without_a_name_asks_who_it_is_instead_of_rewriting_the_text():
    """Antes, «El subtitulo esta mal etiquetado» proponía cambiar el TEXTO del subtítulo."""
    interp = rules.interpret("El subtitulo esta mal etiquetado", "general")
    assert interp.intent == "none" and "Quién habla" in interp.question


def test_the_speaker_of_the_caption_under_the_comment_is_changed_to_the_closest_known_name(project):
    doc = labelled(project[0])
    p = propose(doc, "se coloco a Mariluz cuando en realidad es Leonardo", 1.0)
    assert p["ops"] == [
        {"op": "caption.speaker", "set_id": "set1", "segment_id": p["ops"][0]["segment_id"], "speaker": "Leo"}
    ]
    assert "Mariluz → Leo" in p["summary"][0] and not p["flags"]["ambiguous"]
    cues = __import__("vedit_engine.captions", fromlist=["project_cues"]).project_cues(applied(doc, p))
    assert cues[0]["speaker"] == "Leo" and cues[1]["speaker"] == "Ramon"
    # Un nombre que no es de nadie: se propone como hablante nuevo, marcado como ambiguo (pide confirmación).
    new = propose(doc, "en realidad es Pepe", 1.0)
    assert new["ops"][0]["speaker"] == "Pepe" and new["flags"]["ambiguous"]
    # Ya es de esa persona: no hay nada que cambiar.
    assert propose(doc, "en realidad es Mariluz", 1.0)["status"] == "blocked"


def test_match_speaker_is_cautious():
    from vedit_ai.feedback.planner import match_speaker

    known = ["Leo", "Mariluz", "Ramon"]
    assert match_speaker("leonardo", known) == "Leo"
    assert match_speaker("mari luz", known) == "Mariluz"
    assert match_speaker("Ramón", known) == "Ramon"
    assert match_speaker("Ana", known) is None and match_speaker("", known) is None
    assert match_speaker("Tu", ["Leo", "Tumba"]) is None  # demasiado corto y ambiguo


def test_the_language_model_schema_and_prompt_know_the_speaker_intent():
    from vedit_ai.feedback import llm

    class Fake:
        def chat_json(self, system, user, schema, **_):
            self.user = user
            assert "caption_speaker" in system and "speaker" in schema["required"]
            return {
                "intent": "caption_speaker", "confidence": 0.9, "rationale": "", "question": "", "scope": "sentence",
                "seconds": 0, "direction": "around", "target": "any", "delta_db": 0, "adjust": "none", "text": "",
                "speaker": " Leonardo ", "template": "title", "factor": 1, "amount": 1, "edge": "in", "kind": "crossfade",
            }  # fmt: skip

    fake = Fake()
    interp = llm.interpret(
        fake, "lo dijo el otro", "general", "Hola", speakers="lo dice Mariluz; hablantes del video: Leo, Mariluz"
    )
    assert interp.intent == "caption_speaker" and interp.params == {"speaker": "Leonardo"}
    assert "hablantes del video: Leo, Mariluz" in fake.user


def test_a_comment_over_a_stretch_fixes_the_speaker_of_every_caption_in_it(project):
    doc = labelled(project[0])
    c = {**comment("En realidad es Leo", 0.5), "end": int(6.5 * SEC)}  # cubre los tres subtítulos
    p = build_proposal(Planner(doc), c, rules.interpret(c["text"], "general"))
    assert [o["speaker"] for o in p["ops"]] == ["Leo", "Leo"]  # el tercero ya es de Leo
    cues = __import__("vedit_engine.captions", fromlist=["project_cues"]).project_cues(applied(doc, p))
    assert {x["speaker"] for x in cues} == {"Leo"}
