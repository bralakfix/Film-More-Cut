"""Hablantes en los subtítulos: un color de texto por hablante y su nombre opcional delante (visor, video y archivos)."""

import pytest
from test_captions import doc_with_captions, montage

from vedit_core.errors import VeditError
from vedit_engine.captions import project_cues
from vedit_engine.captions.formats import to_ass, to_srt, to_vtt
from vedit_engine.captions.ops import SPEAKER_PALETTE, with_speaker_colors
from vedit_engine.captions.style import normalize_style
from vedit_engine.timeline import validate_semantics


def labelled():
    """Montaje con subtítulos: el primero lo dice Ana y el resto Beto (como tras «Etiquetar los subtítulos»)."""
    doc, cset = doc_with_captions()
    for i, seg in enumerate(cset["segments"]):
        for w in seg["words"]:
            w["speaker"] = "Ana" if i == 0 else "Beto"
    cset = with_speaker_colors(cset)
    return montage(doc, cset, [(0, 0, 30)])


def test_each_labelled_speaker_gets_its_own_palette_color_and_keeps_it():
    ed = labelled()
    cset = ed.doc["captions"][0]
    assert cset["speakers"] == [
        {"name": "Ana", "color": SPEAKER_PALETTE[0]},
        {"name": "Beto", "color": SPEAKER_PALETTE[1]},
    ]
    # Volver a etiquetar conserva los colores elegidos y da uno libre a un hablante nuevo.
    cset["speakers"][0]["color"] = "#123456"
    cset["segments"][-1]["words"][0]["speaker"] = "Carla"
    again = with_speaker_colors(cset)["speakers"]
    assert again[0] == {"name": "Ana", "color": "#123456"} and again[2]["name"] == "Carla"
    assert len({s["color"] for s in again}) == 3
    # Sin etiquetas no queda lista de hablantes.
    for seg in cset["segments"]:
        for w in seg["words"]:
            w.pop("speaker", None)
    assert "speakers" not in with_speaker_colors(cset)


def test_cues_carry_their_main_speaker_and_color():
    ed = labelled()
    cues = project_cues(ed.doc)
    assert (cues[0]["speaker"], cues[0]["speaker_color"]) == ("Ana", SPEAKER_PALETTE[0])
    assert {c["speaker"] for c in cues[1:]} == {"Beto"}


def test_changing_a_color_is_one_undoable_step_and_bad_input_is_refused():
    ed = labelled()
    set_id = ed.doc["captions"][0]["id"]
    ed.do(op="captions.speakers", set_id=set_id, speakers=[{"name": "beto", "color": "#00ff00"}])
    assert ed.doc["captions"][0]["speakers"][1] == {"name": "Beto", "color": "#00FF00"}
    ed.undo()
    assert ed.doc["captions"][0]["speakers"][1]["color"] == SPEAKER_PALETTE[1]
    for bad, code in (
        ([{"name": "Nadie", "color": "#00FF00"}], "caption_unknown_speaker"),
        ([{"name": "Ana", "color": "verde"}], "caption_bad_color"),
        ([{"name": "Ana", "color": SPEAKER_PALETTE[0]}], "no_change"),
    ):
        with pytest.raises(VeditError) as e:
            ed.do(op="captions.speakers", set_id=set_id, speakers=bad)
        assert e.value.code.endswith(code)
    # Dos hablantes con el mismo nombre no son un proyecto válido.
    ed.doc["captions"][0]["speakers"].append({"name": "ana", "color": "#FFFFFF"})
    with pytest.raises(VeditError):
        validate_semantics(ed.doc)


def test_burned_in_subtitles_use_the_speaker_color_and_optionally_the_name():
    cues = project_cues(labelled().doc)
    ass_color = "&H" + "F7C34F" + "&"  # #4FC3F7 en el orden BGR de ASS
    plain = to_ass(cues, None, 1280, 720)
    first = next(line for line in plain.splitlines() if line.startswith("Dialogue:"))
    assert "\\1c" + ass_color in first and "Ana" not in first
    named = to_ass(cues, {"speaker_names": True}, 1280, 720)
    first = next(line for line in named.splitlines() if line.startswith("Dialogue:"))
    assert "Ana:" in first
    # En modo resalte el nombre no cuenta como palabra activa: la primera palabra sigue resaltándose primero.
    hl = to_ass(cues, {"speaker_names": True, "mode": "highlight"}, 1280, 720)
    first = next(line for line in hl.splitlines() if line.startswith("Dialogue:"))
    assert first.index("Ana:") < first.index("\\1c&H00D4FF&")


def test_text_files_name_the_speaker():
    cues = project_cues(labelled().doc)
    style = normalize_style({"speaker_names": True})
    assert to_srt(cues, style).split("\n")[2].startswith("Ana: ")
    assert "Ana:" not in to_srt(cues, None)  # por defecto el texto no cambia
    vtt = to_vtt(cues, None)
    assert "<v Ana>" in vtt and "<v Beto>" in vtt


def test_free_position_anchors_every_line_where_it_was_dragged():
    cues = project_cues(labelled().doc)
    ass = to_ass(cues, {"position": "custom", "pos_x": 0.25, "pos_y": 0.5}, 1280, 720)
    dialogues = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
    assert dialogues and all(r",,{\pos(320,360)}" in line for line in dialogues)
    assert r"\pos" not in to_ass(cues, None, 1280, 720)
    with pytest.raises(VeditError):
        normalize_style({"position": "custom", "pos_x": 1.5})


def test_the_speaker_of_one_caption_can_be_corrected_and_undone():
    """Informe del usuario: la separación puso «Mariluz» en un subtítulo que dice Leonardo y solo se podía editar el
    texto. Ahora se cambia el hablante de ese subtítulo (todas sus palabras), en un paso deshacible."""
    ed = labelled()
    cset = ed.doc["captions"][0]
    set_id, seg = cset["id"], cset["segments"][1]["id"]
    ed.do(op="caption.speaker", set_id=set_id, segment_id=seg, speaker="ana")  # se escribe como el existente
    cset = ed.doc["captions"][0]
    assert {w["speaker"] for w in cset["segments"][1]["words"]} == {"Ana"}
    assert project_cues(ed.doc)[1]["speaker"] == "Ana"
    # Un nombre nuevo recibe un color libre; quitar el hablante lo deja sin etiqueta.
    ed.do(op="caption.speaker", set_id=set_id, segment_id=seg, speaker="Carla")
    speakers = ed.doc["captions"][0]["speakers"]
    assert [s["name"] for s in speakers] == ["Ana", "Carla", "Beto"] and len({s["color"] for s in speakers}) == 3
    ed.do(op="caption.speaker", set_id=set_id, segment_id=seg, speaker="")
    assert all("speaker" not in w for w in ed.doc["captions"][0]["segments"][1]["words"])
    for _ in range(3):
        ed.undo()
    assert {w["speaker"] for w in ed.doc["captions"][0]["segments"][1]["words"]} == {"Beto"}
    with pytest.raises(VeditError) as e:
        ed.do(op="caption.speaker", set_id=set_id, segment_id=seg, speaker="Beto")
    assert e.value.code.endswith("no_change")
