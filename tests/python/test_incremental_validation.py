"""Validación incremental al editar y copia al escribir (proyectos largos).

Validar el documento entero en cada edición costaba 7,6 s con un proyecto de 2 h 44 min (1,7 MB de subtítulos) y quitar
una sección tardaba 10 s. Ahora `validate_changes` solo recorre lo que cambió, y estas pruebas comprueban que da
exactamente lo mismo que validar todo, con cambios válidos e inválidos a distintas profundidades."""

import copy
import random

import pytest
from test_captions import doc_with_captions, montage

from vedit_core.errors import SchemaValidationError
from vedit_core.jsonpatch import apply_patch
from vedit_core.schemas import validate, validate_changes
from vedit_engine.timeline import apply_edit


def _doc():
    doc, cset = doc_with_captions()
    ed = montage(doc, cset, [(0, 0, 10), (10, 12, 8)])
    ed.do(op="media.section.add", media_id="m1", start=0, end=5 * 705_600_000, name="Inicio")
    d = ed.doc
    validate("project", d)
    return d


def _outcome(fn):
    try:
        fn()
        return "válido"
    except SchemaValidationError as exc:
        return exc.errors


MUTATIONS = [
    ("cambiar el nombre", lambda d: d.__setitem__("name", "Otro")),
    ("nombre vacío", lambda d: d.__setitem__("name", "")),
    ("clave desconocida en la raíz", lambda d: d.__setitem__("x", 1)),
    ("quitar settings.fps", lambda d: d["settings"].pop("fps")),
    ("fps no racional", lambda d: d["settings"].__setitem__("fps", 30)),
    ("quitar una sección", lambda d: d["media"][0]["sections"].pop()),
    ("sección sin fin", lambda d: d["media"][0]["sections"][0].pop("end")),
    ("medio con id vacío", lambda d: d["media"][0].__setitem__("id", "")),
    ("añadir un medio incompleto", lambda d: d["media"].append({"id": "m2"})),
    ("mover un clip", lambda d: d["timeline"]["tracks"][0]["clips"][0].__setitem__("timeline_start", 3)),
    ("inicio de clip negativo", lambda d: d["timeline"]["tracks"][0]["clips"][0].__setitem__("timeline_start", -5)),
    ("clip sin duración", lambda d: d["timeline"]["tracks"][0]["clips"][1].pop("duration")),
    ("palabra sin inicio", lambda d: d["captions"][0]["segments"][0]["words"][0].pop("start")),
    ("texto de palabra numérico", lambda d: d["captions"][0]["segments"][0]["words"][1].__setitem__("text", 7)),
    ("color de hablante", lambda d: d["captions"][0].__setitem__("speakers", [{"name": "Ana", "color": "#FFFFFF"}])),
    ("color de hablante no texto", lambda d: d["captions"][0].__setitem__("speakers", [{"name": "Ana", "color": 3}])),
    ("reordenar segmentos", lambda d: d["captions"][0]["segments"].reverse()),
    ("borrar los subtítulos", lambda d: d.pop("captions")),
    ("schema_version", lambda d: d.__setitem__("schema_version", 3)),
]


@pytest.mark.parametrize(("label", "mutate"), MUTATIONS, ids=[m[0] for m in MUTATIONS])
def test_validating_only_the_changes_gives_the_same_result_as_validating_everything(label, mutate):
    old = _doc()
    new = copy.deepcopy(old)
    mutate(new)
    assert _outcome(lambda: validate_changes("project", old, new)) == _outcome(lambda: validate("project", new)), label


def test_many_random_changes_agree_with_the_full_validation():
    rng = random.Random(7)
    base = _doc()
    values = [None, "", "x", -1, 0, 3.5, True, [], {}, {"a": 1}]
    paths = []

    def collect(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                paths.append((*path, k))
                collect(v, (*path, k))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                paths.append((*path, i))
                collect(v, (*path, i))

    collect(base, ())
    for _ in range(300):
        new = copy.deepcopy(base)
        *parent_path, last = rng.choice(paths)
        parent = new
        for p in parent_path:
            parent = parent[p]
        if rng.random() < 0.3 and isinstance(parent, dict):
            parent.pop(last)
        else:
            parent[last] = copy.deepcopy(rng.choice(values))
        incremental = _outcome(lambda n=new: validate_changes("project", base, n))
        assert incremental == _outcome(lambda n=new: validate("project", n)), (parent_path, last)


def test_apply_patch_leaves_the_original_untouched_and_shares_what_did_not_change():
    doc = _doc()
    before = copy.deepcopy(doc)
    sec = doc["media"][0]["sections"][0]["id"]
    patch = apply_edit(doc, {"op": "media.section.delete", "media_id": "m1", "section_ids": [sec]}).patch
    new, inverse = apply_patch(doc, patch)
    assert doc == before  # el original no cambia
    assert new["media"][0].get("sections", []) == []
    assert new["captions"] is doc["captions"]  # lo que no cambia se comparte (sin copiarlo)
    assert new["timeline"] is doc["timeline"]
    back, _ = apply_patch(new, inverse)
    assert back == before  # la inversa deshace exactamente


def test_an_edit_that_does_not_touch_the_captions_does_not_patch_them():
    doc = _doc()
    sec = doc["media"][0]["sections"][0]["id"]
    patch = apply_edit(doc, {"op": "media.section.delete", "media_id": "m1", "section_ids": [sec]}).patch
    assert all(not op["path"].startswith("/captions") for op in patch)
