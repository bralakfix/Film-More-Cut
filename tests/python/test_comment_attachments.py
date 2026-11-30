"""Imágenes y stickers desde un comentario (etapa 11 del plan A–H): adjunto validado en el comentario, interpretación sin
modelo («sticker de estrella arriba a la derecha»), propuesta que pone el gráfico en el tramo y exportación real con la
imagen importada (respetando su transparencia)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from p6_helpers import ensure_renderer, export, ff, frame_rgb, solid_video
from timeline_helpers import SEC, edit, make_doc

from vedit_ai.feedback import rules
from vedit_ai.feedback.intents import STICKERS
from vedit_ai.feedback.planner import Planner, build_proposal
from vedit_core.errors import VeditError
from vedit_core.jsonpatch import apply_patch
from vedit_core.schemas import validate
from vedit_engine import comments
from vedit_engine.timeline import apply_steps, edit_step


def _png_with_hole(path: Path) -> Path:
    """PNG 200×200: cuadrado rojo opaco de 100×100 en el centro y borde TRANSPARENTE."""
    if not path.exists():
        subprocess.run(
            [ff(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=100x100,format=rgba",
             "-vf", "pad=200:200:50:50:color=black@0", "-frames:v", "1", str(path)],
            check=True,
        )  # fmt: skip
    return path


@pytest.fixture
def files(tmp_path):
    return {"blue.mp4": solid_video(tmp_path / "blue.mp4", "blue", 320, 240, 3), "img.png": _png_with_hole(tmp_path / "img.png")}  # fmt: skip


@pytest.fixture
def doc_ids(files):
    doc, ids = make_doc(files, ["blue.mp4", "img.png"])
    doc["settings"].update(width=320, height=240)
    doc, _ = edit(doc, op="clip.add", media_id=ids["blue.mp4"], start=0)
    return doc, ids


def _with_comment(doc: dict, **kw) -> tuple[dict, dict]:
    result = comments.add_comment(doc, 1, kw.pop("text", ""), kw.pop("type_", "graphic"), kw.pop("t", 0), **kw)
    new, _ = apply_patch(doc, result.patch)
    validate("project", new)  # el adjunto cumple el esquema del proyecto
    listed = next(c for c in comments.listing(new) if c["id"] == result.info["comment_id"])
    return new, listed


# ---- Motor: el adjunto se valida -----------------------------------------------------------------------------------------


def test_adjuntar_una_imagen_importada_y_texto_por_defecto(doc_ids):
    doc, ids = doc_ids
    doc, c = _with_comment(doc, attachment={"kind": "image", "media_id": ids["img.png"], "position": "top_right"})
    assert c["attachment"] == {"kind": "image", "media_id": ids["img.png"], "position": "top_right"}
    assert c["text"] == "Poner esta imagen aquí"  # sin texto, el comentario dice qué es


@pytest.mark.parametrize(
    "attachment, code",
    [
        ({"kind": "image", "media_id": "nope"}, "timeline.unknown_media"),
        ({"kind": "image"}, "timeline.unknown_media"),
        ({"kind": "sticker", "template": "builtin.effect.blur"}, "timeline.bad_argument"),
        ({"kind": "gif"}, "timeline.bad_argument"),
        ({"kind": "sticker", "template": "builtin.graphics.sticker-starburst", "position": "fuera"}, "timeline.bad_argument"),
    ],
)  # fmt: skip
def test_adjuntos_no_validos_se_rechazan(doc_ids, attachment, code):
    with pytest.raises(VeditError) as exc:
        comments.add_comment(doc_ids[0], 1, "x", "graphic", 0, attachment=attachment)
    assert exc.value.code == code


def test_un_video_no_vale_como_imagen_adjunta(doc_ids):
    doc, ids = doc_ids
    with pytest.raises(VeditError) as exc:
        comments.add_comment(doc, 1, "x", "graphic", 0, attachment={"kind": "image", "media_id": ids["blue.mp4"]})
    assert "imagen" in exc.value.user_message


def test_cambiar_y_quitar_el_adjunto(doc_ids):
    doc, _ = doc_ids
    doc, c = _with_comment(doc, text="pon algo", attachment={"kind": "sticker", "template": STICKERS["star"]["template"]})
    r = comments.update_comment(doc, c["id"], attachment={"kind": "sticker", "template": STICKERS["check"]["template"]})
    doc, _ = apply_patch(doc, r.patch)
    assert doc["comments"][0]["attachment"]["template"] == STICKERS["check"]["template"]
    doc, _ = apply_patch(doc, comments.update_comment(doc, c["id"], attachment=None).patch)
    assert "attachment" not in doc["comments"][0]


# ---- Reglas: stickers, posición y duración sin modelo --------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, sticker, position, seconds",
    [
        ("pon un sticker de estrella arriba a la derecha", "star", "top_right", None),
        ("agrega una flecha que señale aquí durante 3 segundos", "arrow", None, 3.0),
        ("pon una etiqueta de oferta abajo a la izquierda 5 s", "offer", "bottom_left", 5.0),
        ("coloca un bocadillo en el centro", "bubble", "center", None),
    ],
)
def test_reglas_entienden_stickers(text, sticker, position, seconds):
    interp = rules.interpret(text, "general")
    assert interp.intent == "add_graphic" and interp.params["kind"] == "sticker"
    assert interp.params["template"] == STICKERS[sticker]["template"]
    assert interp.params["position"] == position and interp.params["seconds"] == seconds


def test_sticker_sin_decir_cual_pregunta_en_vez_de_inventar():
    interp = rules.interpret("pon un sticker aquí", "general")
    assert interp.intent == "none" and "destello estelar" in interp.question


def test_imagen_sin_adjunto_pide_adjuntarla():
    interp = rules.interpret("pon una imagen de una explosión aquí", "general")
    assert interp.intent == "none" and "Adjunta la imagen" in interp.question


def test_mas_brillo_sigue_siendo_color_y_no_un_sticker():
    interp = rules.interpret("pon más brillo", "general")
    assert interp is None or interp.intent != "add_graphic"


def test_un_titulo_sigue_siendo_un_rotulo_de_texto():
    interp = rules.interpret("pon un título que diga «Nuevo capítulo»", "general")
    assert interp.intent == "add_graphic" and interp.params.get("kind") is None and interp.params["template"] == "title"


# ---- Planificador: el gráfico va al tramo del comentario -----------------------------------------------------------------


def _proposal(doc: dict, comment: dict) -> dict:
    interp = rules.interpret_attachment(comment["text"], comment["attachment"]) if comment.get("attachment") else rules.interpret(comment["text"], comment["type"])  # fmt: skip
    return build_proposal(Planner(doc), comment, interp)


def test_imagen_adjunta_en_un_tramo_ocupa_el_tramo_y_su_posicion(doc_ids):
    doc, ids = doc_ids
    doc, c = _with_comment(doc, text="ponla arriba a la izquierda", duration=2 * SEC,
                           attachment={"kind": "image", "media_id": ids["img.png"]})  # fmt: skip
    p = _proposal(doc, c)
    assert p["status"] == "proposed", p["blocked_reason"]
    op = p["ops"][0]
    assert op["op"] == "graphic.add" and op["start"] == 0 and op["duration"] == 2 * SEC
    node = op["scene"]["nodes"][0]
    assert node["src"] == f"media:{ids['img.png']}" and (node["x"], node["y"]) == (0.22, 0.22)
    assert "arriba a la izquierda" in p["summary"][0]


def test_sticker_con_posicion_y_sticker_de_sitio_fijo(doc_ids):
    doc, _ = doc_ids
    doc, c = _with_comment(doc, text="pon un sticker de estrella abajo a la derecha durante 2 s")
    p = _proposal(doc, c)
    op = p["ops"][0]
    assert op["template"]["id"] == STICKERS["star"]["template"]
    assert (op["template"]["params"]["x"], op["template"]["params"]["y"]) == (0.78, 0.78)
    assert op["duration"] == 2 * SEC
    doc, c2 = _with_comment(doc, text="arriba", t=SEC,
                            attachment={"kind": "sticker", "template": STICKERS["frame"]["template"], "position": "top"})  # fmt: skip
    p2 = _proposal(doc, c2)
    assert p2["status"] == "proposed" and "x" not in p2["ops"][0]["template"]["params"]
    assert p2["flags"]["ambiguous"] and any("sitio fijo" in r for r in p2["confirm_reasons"])


def test_si_la_imagen_se_quito_del_proyecto_la_propuesta_se_bloquea(doc_ids):
    doc, ids = doc_ids
    doc, c = _with_comment(doc, attachment={"kind": "image", "media_id": ids["img.png"]})
    doc = {**doc, "media": [m for m in doc["media"] if m["id"] != ids["img.png"]]}
    p = _proposal(doc, c)
    assert p["status"] == "blocked" and "ya no está" in p["blocked_reason"]


# ---- Exportación real: la imagen importada sale en el vídeo con su transparencia ----------------------------------------


@pytest.mark.integration
def test_la_imagen_del_comentario_se_exporta_con_su_transparencia(doc_ids, tmp_path):
    ensure_renderer()
    doc, ids = doc_ids
    doc, c = _with_comment(doc, duration=2 * SEC, attachment={"kind": "image", "media_id": ids["img.png"], "position": "center"})
    p = _proposal(doc, c)
    _result, doc = apply_steps(doc, [edit_step(e) for e in p["ops"]], "comentario")
    validate("project", doc)
    out, _report, _plan = export(doc, tmp_path, w=320, h=240)
    inside = frame_rgb(out, 1.0)  # dentro del tramo
    center = inside[110:130, 150:170].mean(axis=(0, 1))
    corner = inside[5:25, 5:25].mean(axis=(0, 1))
    assert center[0] > 180 and center[2] < 80, center  # el cuadrado rojo de la imagen
    assert corner[2] > 180 and corner[0] < 80, corner  # fuera de la imagen sigue el vídeo azul
    # La imagen ocupa 0,9 del alto (216 px, x de 52 a 268); su cuadrado rojo es la mitad central (x de 106 a 214). En su
    # borde transparente (x = 75, dentro de su caja) tiene que verse el azul del vídeo, no negro ni blanco.
    ring = inside[120, 75]
    assert ring[2] > 180 and ring[0] < 80, ring
    after = frame_rgb(out, 2.5)  # pasado el tramo, ya no está
    assert np.abs(after[110:130, 150:170].mean(axis=(0, 1)) - np.array([0, 0, 255])).max() < 80
