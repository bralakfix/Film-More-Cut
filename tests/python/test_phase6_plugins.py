"""Fase 6: plugins declarativos (efectos, transiciones, plantillas de gráficos), permisos y catálogo."""

import copy
import json
from pathlib import Path

import pytest

from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.graphics import instantiate, validate_scene
from vedit_engine.plugins import PluginCatalog, discover
from vedit_engine.plugins import templates as tpl

F = tb.FLICKS_PER_SECOND

EFFECT = {
    "schema_version": 1,
    "id": "x.effect.blur",
    "name": "Desenfoque de prueba",
    "version": "1.0.0",
    "type": "effect",
    "core_api": {"min": "1.0", "max_exclusive": "2.0"},
    "permissions": [],
    "config_schema": {
        "type": "object",
        "properties": {
            "sigma": {"type": "number", "minimum": 0.5, "maximum": 40, "default": 6},
            "mode": {"type": "string", "enum": ["fast", "slow"], "default": "fast"},
            "tint": {"type": "string", "format": "color", "default": "#00ff00"},
        },
    },
    "entry": {"kind": "declarative", "ffmpeg_filter": "gblur=sigma={sigma}"},
}


def write(base: Path, manifest: dict, files: dict[str, str] | None = None, source: str = "user") -> Path:
    folder = base / source / manifest["id"]
    folder.mkdir(parents=True)
    (folder / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name, text in (files or {}).items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def status(base: Path, plugin_id: str):
    return next(r for r in discover(base) if r.id == plugin_id)


def variant(**changes) -> dict:
    m = copy.deepcopy(EFFECT)
    for k, v in changes.items():
        m[k] = v
    return m


# ---- Plantillas de filtros ---------------------------------------------------------------------------------------------


def test_split_respects_quotes_parentheses_and_escapes():
    chain = "geq=lum='if(gt(X,10),1,2)':a=1,gblur=sigma=3,drawbox=color=red\\,blue"
    assert [p.split("=")[0] for p in tpl.split_top_level(chain, ",")] == ["geq", "gblur", "drawbox"]
    assert tpl.filter_names("hue=s=0,vflip") == ["hue", "vflip"]


@pytest.mark.parametrize(
    ("template", "needle"),
    [
        ("movie=/etc/passwd", "no está permitido"),
        ("gblur=sigma=3;hflip", "una sola cadena"),
        ("gblur=sigma=3,[0:v]hflip", "una sola cadena"),
        ("gblur=sigma={missing}", "no es un parámetro declarado"),
        ("subtitles=file.srt", "no está permitido"),
        ("lut3d=file={sigma}", "permiso"),
    ],
)
def test_template_checks_reject_dangerous_or_wrong_templates(template, needle):
    errors = tpl.check_filter_template(template, "effect", EFFECT["config_schema"], [])
    assert errors and any(needle in e for e in errors), errors


def test_lut3d_needs_a_declared_read_permission():
    assert tpl.check_filter_template("lut3d=file=x", "effect", {}, ["fs.read:project"]) == []
    assert tpl.check_filter_template("lut3d=file=x", "effect", {}, [])


def test_transition_must_be_a_single_xfade():
    assert tpl.check_filter_template("xfade=transition=fade:duration={duration}", "transition", {}, []) == []
    assert tpl.check_filter_template("hflip", "transition", {}, [])
    assert tpl.check_filter_template("xfade=transition=fade,hflip", "transition", {}, [])


def test_resolve_params_validates_ranges_choices_and_colors():
    schema = EFFECT["config_schema"]
    assert tpl.resolve_params("x", schema, None) == {"sigma": 6.0, "mode": "fast", "tint": "#00ff00"}
    for bad in ({"sigma": 99}, {"sigma": "mucho"}, {"mode": "otro"}, {"tint": "verde"}, {"nuevo": 1}):
        with pytest.raises(VeditError):
            tpl.resolve_params("x", schema, bad)


def test_render_template_formats_values_only_after_validation():
    schema = EFFECT["config_schema"]
    values = tpl.resolve_params("x", schema, {"sigma": 2.5, "tint": "#ff8000"})
    out = tpl.render_template("gblur=sigma={sigma}:c={tint}:m={mode}", schema, values)
    assert out == "gblur=sigma=2.5:c=0xFF8000:m=fast"


# ---- Registro y permisos ------------------------------------------------------------------------------------------------


def test_valid_declarative_effect_loads(tmp_path):
    write(tmp_path, EFFECT)
    assert status(tmp_path, "x.effect.blur").status == "loaded"


def test_plugin_with_insufficient_permissions_is_rejected(tmp_path):
    """Pide leer un archivo (lut3d) sin declarar el permiso: se rechaza con el motivo, y no se puede usar."""
    bad = variant(id="x.effect.lut", entry={"kind": "declarative", "ffmpeg_filter": "lut3d=file={path}"})
    bad["config_schema"] = {
        "type": "object",
        "properties": {"path": {"type": "string", "format": "path", "default": "/x"}},
    }
    write(tmp_path, bad)
    rec = status(tmp_path, "x.effect.lut")
    assert rec.status == "rejected"
    assert any("permiso" in e for e in rec.errors), rec.errors
    with pytest.raises(VeditError) as exc:
        PluginCatalog(discover(tmp_path)).get("x.effect.lut", "effect")
    assert exc.value.code == "plugins.unavailable"


def test_same_plugin_with_the_permission_declared_is_accepted(tmp_path):
    ok = variant(id="x.effect.lut", permissions=["fs.read:project"])
    ok["entry"] = {"kind": "declarative", "ffmpeg_filter": "lut3d=file={path}"}
    ok["config_schema"] = {
        "type": "object",
        "properties": {"path": {"type": "string", "format": "path", "default": "/x"}},
    }
    write(tmp_path, ok)
    assert status(tmp_path, "x.effect.lut").status == "loaded"


@pytest.mark.parametrize(
    "changes",
    [
        {"permissions": ["network"]},
        {"permissions": ["gpu"]},
        {"entry": {"kind": "declarative", "ffmpeg_filter": "movie=x.mp4"}},
        {"type": "ai_tool"},
        {"entry": {"kind": "python", "module": "x.main"}},
    ],
)
def test_declarative_plugins_cannot_gain_extra_powers(tmp_path, changes):
    write(tmp_path, variant(**changes))
    assert status(tmp_path, "x.effect.blur").status == "rejected"


def test_filter_plugin_without_template_is_rejected(tmp_path):
    write(tmp_path, variant(entry={"kind": "declarative"}))
    assert status(tmp_path, "x.effect.blur").status == "rejected"


def test_text_parameters_are_only_allowed_in_graphics_templates(tmp_path):
    bad = variant()
    bad["config_schema"]["properties"]["label"] = {"type": "string", "format": "text", "maxLength": 20, "default": "x"}
    write(tmp_path, bad)
    assert status(tmp_path, "x.effect.blur").status == "rejected"


# ---- Plugins incluidos --------------------------------------------------------------------------------------------------


def test_all_builtin_plugins_load(root):
    records = discover(root / "plugins")
    builtin = [r for r in records if r.source == "builtin"]
    assert len(builtin) >= 30
    bad = [(r.id, r.errors) for r in builtin if r.status != "loaded"]
    assert not bad, bad
    kinds = {r.type for r in builtin}
    assert {"effect", "transition", "graphics_template"} <= kinds


def test_every_builtin_effect_and_transition_has_a_shader_and_declares_its_fidelity(root):
    for rec in discover(root / "plugins"):
        if rec.type in ("effect", "transition"):
            shader = rec.read_file(rec.entry["preview_shader"]) if rec.entry["preview_shader"] else ""
            assert shader.strip()
            assert rec.entry["preview"] in ("exact", "approximate", "none")
            if rec.entry["preview"] == "none":
                # Fase 10b: solo efectos que miran varios fotogramas; la vista previa los deja pasar sin tocar la imagen
                assert rec.type == "effect" and "return src(uv);" in shader, rec.id


@pytest.mark.parametrize("seconds", [0.4, 1.0, 5.0, 30.0])
@pytest.mark.parametrize("aspect", [16 / 9, 9 / 16, 1.0])
def test_every_builtin_template_makes_a_valid_scene_for_any_duration_and_aspect(root, seconds, aspect):
    cat = PluginCatalog(discover(root / "plugins"))
    for rec in cat.records("graphics_template"):
        data = json.loads(rec.read_file(rec.entry["scene"]))
        scene = instantiate(data, rec.config_schema, None, aspect=aspect, duration=round(seconds * F), plugin_id=rec.id)
        validate_scene(scene)
        # Todos los keyframes quedan dentro de la duración del clip.
        from vedit_engine.graphics.scene import walk

        for node, _ in walk(scene["nodes"]):
            for pts in (node.get("keys") or {}).values():
                assert all(p["t"] <= round(seconds * F) for p in pts)


def test_a_new_effect_and_transition_work_without_touching_the_core(tmp_path, root):
    """Un plugin de usuario (sin código) añade un efecto y una transición nuevos: el catálogo los usa tal cual."""
    effect = variant(id="user.effect.warm")
    effect["entry"] = {"kind": "declarative", "ffmpeg_filter": "colorbalance=rs={sigma}"}
    effect["config_schema"]["properties"] = {"sigma": {"type": "number", "minimum": 0, "maximum": 1, "default": 0.5}}
    write(tmp_path, effect)
    transition = variant(
        id="user.transition.iris",
        type="transition",
        entry={
            "kind": "declarative",
            "ffmpeg_filter": "xfade=transition=custom:expr='if(gt(X,W*P),A,B)':duration={duration}",
        },
        config_schema={"type": "object", "properties": {}},
    )
    write(tmp_path, transition)
    cat = PluginCatalog(discover(tmp_path))
    chain, alpha = cat.effect_filter("user.effect.warm", {"sigma": 0.25})
    assert chain == "colorbalance=rs=0.25" and alpha is False
    assert cat.transition_filter("user.transition.iris", None, "0.5") == (
        "xfade=transition=custom:expr='if(gt(X,W*P),A,B)':duration=0.5:offset=0"
    )
    with pytest.raises(VeditError):
        cat.effect_filter("user.effect.warm", {"sigma": 5})  # fuera de rango
    with pytest.raises(VeditError):
        cat.effect_filter("user.transition.iris", None)  # tipo equivocado
    with pytest.raises(VeditError):
        cat.effect_filter("nadie.effect.x", None)
