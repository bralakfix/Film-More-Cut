"""Fase 6: motor de escenas (validación, plantillas, operaciones) y exportación offscreen con Electron."""

import hashlib
import json
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from p6_helpers import ROOT, ensure_renderer, export, frame_rgb, pattern_video, png_rgba, settings
from timeline_helpers import SEC, edit, make_doc

from vedit_core.errors import VeditError
from vedit_core.schemas import validate
from vedit_engine.graphics import SceneJob, anim, frame_times, is_static, render_frames, validate_scene
from vedit_engine.graphics import export as gexport
from vedit_engine.graphics.scene import MAX_NODES
from vedit_engine.render import build_plan, run_export

F = SEC
CASES = json.loads((ROOT / "tests" / "fixtures" / "scene_cases.json").read_text(encoding="utf-8"))


def scene(*nodes, background=None):
    out = {"schema_version": 1, "nodes": list(nodes)}
    if background:
        out["background"] = background
    return out


def rect(nid="r", **kw):
    return {"id": nid, "type": "shape", "shape": "rect", "width": 0.2, "height": 0.2, "fill": "#ff0000", **kw}


# ---- Curvas ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES["cases"], ids=[c["name"] for c in CASES["cases"]])
def test_keyframe_curves_match_the_shared_vectors(case):
    assert abs(anim.value_at(case["points"], case["t"]) - case["expected"]) < 1e-4


# ---- Validación -----------------------------------------------------------------------------------------------------------


def test_a_valid_scene_passes_both_the_schema_and_the_semantic_checks():
    s = scene(
        {"id": "t", "type": "text", "text": "Hola", "font": "Montserrat", "style": "Bold", "color": "#ffffff",
         "keys": {"opacity": [{"t": 0, "v": 0}, {"t": F, "v": 1, "ease": "ease_out_back"}]}},
        {"id": "g", "type": "group", "children": [rect("inner")]},
        background="#00000080",
    )  # fmt: skip
    validate_scene(s)
    validate("scene", s)


@pytest.mark.parametrize(
    ("scene_value", "needle"),
    [
        (scene({"id": "a", "type": "nodo"}), "Tipo de nodo"),
        (scene(rect("a"), rect("a")), "repetido"),
        (scene({"id": "t", "type": "text", "text": "x", "font": "Comic Sans"}), "no está instalada"),
        (scene({"id": "t", "type": "text", "text": "x", "style": "Bold", "font": "Anton"}), "no tiene el estilo"),
        (scene(rect(fill="rojo")), "color"),
        (scene(rect(opacity=2)), "entre"),
        (scene(rect(keys={"opacity": [{"t": 5, "v": 1}, {"t": 5, "v": 0}]})), "orden"),
        (scene(rect(keys={"nombre": [{"t": 0, "v": 1}]})), "animar"),
        (scene(rect(keys={"opacity": [{"t": 0, "v": 1, "ease": "rebote"}]})), "suavización"),
        (scene({"id": "i", "type": "image", "src": "../secreto.png"}), "src"),
        (scene({"id": "i", "type": "image", "src": "file:///c/x.png"}), "src"),
        (scene({"id": "t", "type": "text", "text": "x" * 500}), "texto"),
        (scene(rect(nombre_raro=1)), "propiedad no válida"),
        (scene(rect(start=10, end=5)), "posterior"),
        ({"schema_version": 2, "nodes": []}, "formato"),
        (scene(*[rect(f"n{i}") for i in range(MAX_NODES + 1)]), "nodos"),
    ],
)
def test_invalid_scenes_are_refused_with_a_clear_message(scene_value, needle):
    with pytest.raises(VeditError) as exc:
        validate_scene(scene_value)
    assert needle in exc.value.user_message, exc.value.user_message


def test_groups_cannot_nest_too_deep():
    node = rect("leaf")
    for i in range(5):
        node = {"id": f"g{i}", "type": "group", "children": [node]}
    with pytest.raises(VeditError):
        validate_scene(scene(node))


def test_static_detection_and_frame_times():
    static = scene(rect())
    animated = scene(rect(keys={"x": [{"t": 0, "v": 0.2}, {"t": 2 * F, "v": 0.8}]}))
    assert is_static(static, 0, 10 * F)
    assert not is_static(animated, 0, 10 * F)
    assert is_static(animated, 3 * F, 5 * F)  # tras la última keyframe ya no cambia
    assert frame_times(static, 0, 4 * F, Fraction(30)) == [0]
    times = frame_times(animated, 0, SEC, Fraction(30000, 1001))
    assert len(times) == 30 and times[0] == 0 and times[1] == round(Fraction(F * 1001, 30000))
    shifted = frame_times(animated, F, SEC, Fraction(30))  # el clip empieza en el segundo 1 de la escena
    assert shifted[0] == F and shifted[-1] == F + round(Fraction(29 * F, 30))


# ---- Operaciones de la línea de tiempo ------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def pat(tmp_path_factory):
    return pattern_video(tmp_path_factory.mktemp("p6scene") / "pat.mp4")


@pytest.fixture
def base(pat):
    doc, ids = make_doc({"p": pat}, ["p"])
    doc, info = edit(doc, op="clip.add", media_id=ids["p"], start=0)
    return doc, ids, info


def add_graphic(doc, template="builtin.graphics.title", start=SEC, duration=3 * SEC, **params):
    return edit(doc, op="graphic.add", start=start, duration=duration, template={"id": template, "params": params})


def graphics_clips(doc):
    return [(t, c) for t in doc["timeline"]["tracks"] if t["kind"] == "graphics" for c in t["clips"]]


def test_adding_a_graphic_creates_a_graphics_track_on_top(base):
    doc, _, _ = base
    doc, info = add_graphic(doc, text="Hola")
    assert doc["timeline"]["tracks"][0]["kind"] == "graphics" and doc["timeline"]["tracks"][0]["name"] == "Gráficos 1"
    ((_, clip),) = graphics_clips(doc)
    assert clip["media_id"] is None and clip["origin"] == "template" and clip["name"] == "Título"
    assert clip["template"]["id"] == "builtin.graphics.title" and clip["template"]["params"] == {"text": "Hola"}
    assert clip["scene"]["nodes"][0]["text"] == "Hola"
    validate_scene(clip["scene"])
    assert clip["id"] == info["clip_id"]


def test_a_second_graphic_reuses_the_track_when_free_and_makes_another_when_overlapping(base):
    doc, _, _ = base
    doc, _ = add_graphic(doc, start=0, duration=SEC)
    doc, _ = add_graphic(doc, start=2 * SEC, duration=SEC)
    assert len([t for t in doc["timeline"]["tracks"] if t["kind"] == "graphics"]) == 1
    doc, _ = add_graphic(doc, start=SEC // 2, duration=SEC)
    assert len([t for t in doc["timeline"]["tracks"] if t["kind"] == "graphics"]) == 2


def test_ai_suggested_origin_is_recorded(base):
    doc, _, _ = base
    doc, _ = edit(doc, op="graphic.add", start=0, duration=SEC, origin="ai_suggested",
                  template={"id": "builtin.graphics.counter", "params": {"number": 40}})  # fmt: skip
    assert graphics_clips(doc)[0][1]["origin"] == "ai_suggested"
    with pytest.raises(VeditError):
        edit(
            doc,
            op="graphic.add",
            start=5 * SEC,
            duration=SEC,
            origin="inventado",
            template={"id": "builtin.graphics.title"},
        )


@pytest.mark.parametrize(
    "args",
    [
        {"template": {"id": "builtin.graphics.no-existe"}},
        {"template": {"id": "builtin.effect.blur"}},
        {"template": {"id": "builtin.graphics.title", "params": {"size": 9}}},
        {"template": {"id": "builtin.graphics.title", "params": {"inventado": 1}}},
        {"template": {"id": "builtin.graphics.title", "params": {"text": "x" * 500}}},
        {"scene": {"schema_version": 1, "nodes": [{"id": "x", "type": "magia"}]}},
        {},
    ],
)
def test_bad_graphics_are_refused(base, args):
    doc, _, _ = base
    with pytest.raises(VeditError):
        edit(doc, op="graphic.add", start=0, duration=SEC, **args)


def test_graphic_update_regenerates_the_scene_from_the_template(base):
    doc, _, _ = base
    doc, info = add_graphic(doc, text="Uno", size=0.1)
    doc, _ = edit(doc, op="graphic.update", clip_id=info["clip_id"], params={"text": "Dos"})
    clip = graphics_clips(doc)[0][1]
    assert clip["scene"]["nodes"][0]["text"] == "Dos" and clip["scene"]["nodes"][0]["size"] == 0.1
    assert clip["template"]["params"] == {"text": "Dos", "size": 0.1}
    doc, _ = edit(
        doc, op="graphic.update", clip_id=info["clip_id"], params={"size": None}
    )  # volver al valor por defecto
    assert "size" not in graphics_clips(doc)[0][1]["template"]["params"]
    with pytest.raises(VeditError):
        edit(doc, op="graphic.update", clip_id=info["clip_id"], params={"size": 99})


def test_trimming_a_template_graphic_moves_its_animations_with_the_clip_end(base):
    doc, _, _ = base
    doc, info = add_graphic(doc, duration=4 * SEC)
    exit_before = max(p["t"] for p in graphics_clips(doc)[0][1]["scene"]["nodes"][0]["keys"]["opacity"])
    doc, _ = edit(doc, op="clip.trim", clip_id=info["clip_id"], edge="end", time=3 * SEC)
    clip = graphics_clips(doc)[0][1]
    assert clip["duration"] == 2 * SEC and clip["template"]["duration"] == 2 * SEC
    assert max(p["t"] for p in clip["scene"]["nodes"][0]["keys"]["opacity"]) == 2 * SEC < exit_before
    doc, _ = edit(doc, op="clip.trim", clip_id=info["clip_id"], edge="start", time=SEC + SEC // 2)
    clip = graphics_clips(doc)[0][1]
    assert clip["source_in"] == 0 and clip["duration"] == SEC + SEC // 2


def test_splitting_a_graphic_gives_each_half_its_own_entry_and_exit(base):
    doc, _, _ = base
    doc, info = add_graphic(doc, start=0, duration=4 * SEC)
    doc, _ = edit(doc, op="clip.split", clip_id=info["clip_id"], time=2 * SEC)
    clips = [c for _, c in graphics_clips(doc)]
    assert [c["duration"] for c in clips] == [2 * SEC, 2 * SEC]
    for c in clips:
        validate_scene(c["scene"])
        assert c["template"]["duration"] == 2 * SEC and c["source_in"] == 0


def test_editing_an_element_by_hand_detaches_the_graphic_from_its_template(base):
    doc, _, _ = base
    doc, info = add_graphic(doc, text="Original")
    doc, _ = edit(
        doc,
        op="scene.node.update",
        clip_id=info["clip_id"],
        node_id="title",
        props={"text": "A mano", "color": "#ff0000"},
    )
    clip = graphics_clips(doc)[0][1]
    assert clip["scene"]["nodes"][0]["text"] == "A mano" and "template" not in clip
    with pytest.raises(VeditError):
        edit(doc, op="graphic.update", clip_id=info["clip_id"], params={"text": "x"})
    for bad in (
        {"node_id": "nadie", "props": {"text": "x"}},
        {"node_id": "title", "props": {"id": "otro"}},
        {"node_id": "title", "props": {"color": "rojo"}},
    ):
        with pytest.raises(VeditError):
            edit(doc, op="scene.node.update", clip_id=info["clip_id"], **bad)
    kept, _ = edit(
        doc, op="clip.trim", clip_id=info["clip_id"], edge="end", time=2 * SEC
    )  # ya no se rehace con la duración
    assert graphics_clips(kept)[0][1]["scene"] == clip["scene"]


def test_graphics_and_media_clips_do_not_mix_on_tracks(base):
    doc, ids, info = base
    doc, g = add_graphic(doc)
    video_track = info["track_id"]
    with pytest.raises(VeditError):
        edit(doc, op="clip.move", clip_id=g["clip_id"], start=0, track_id=video_track)
    with pytest.raises(VeditError):
        edit(doc, op="clip.add", media_id=ids["p"], start=10 * SEC, track_id=g["track_id"])
    with pytest.raises(VeditError):
        edit(doc, op="clip.speed", clip_id=g["clip_id"], speed=2)


def test_the_document_with_graphics_validates_against_the_project_schema(base):
    doc, _, _ = base
    doc, _ = add_graphic(doc)
    doc, _ = edit(doc, op="graphic.add", start=5 * SEC, duration=SEC, template={"id": "builtin.graphics.title"})
    validate("project", doc)


# ---- Exportación offscreen con Electron ---------------------------------------------------------------------------------


@pytest.fixture(scope="module", autouse=True)
def _renderer():
    ensure_renderer()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


RICH = scene(
    {"id": "bg", "type": "shape", "shape": "rect", "x": 0.5, "y": 0.5, "width_frac": 0.8, "height": 0.4, "radius": 0.04,
     "fill": "#1a73e8", "stroke": {"color": "#ffffff", "width": 0.01}},
    {"id": "t", "type": "text", "text": "Hola {value} %", "font": "Montserrat", "style": "Bold", "size": 0.09, "color": "#ffffff",
     "shadow": {"color": "#000000", "blur": 0.01, "dx": 0.004, "dy": 0.004}, "decimals": 1, "rotation": 3,
     "keys": {"value": [{"t": 0, "v": 0}, {"t": 2 * F, "v": 100}], "opacity": [{"t": 0, "v": 0.2}, {"t": F, "v": 1}]}},
    {"id": "a", "type": "shape", "shape": "arrow", "x": 0.2, "y": 0.8, "dx": 0.3, "dy": -0.2, "head": 0.05,
     "stroke": {"color": "#ffd60a", "width": 0.012}, "keys": {"draw": [{"t": 0, "v": 0}, {"t": 2 * F, "v": 1}]}},
    {"id": "c", "type": "shape", "shape": "ellipse", "x": 0.8, "y": 0.25, "width": 0.2, "height": 0.2, "stroke": {"color": "#ff3b30", "width": 0.01}},
)  # fmt: skip


def test_electron_frames_are_deterministic(tmp_path):
    times = [0, F // 2, F, 2 * F]
    a = render_frames(SceneJob(RICH, 640, 360, times), tmp_path / "a")
    b = render_frames(SceneJob(RICH, 640, 360, times), tmp_path / "b")
    assert [sha(f) for f in sorted(a.glob("frame_*.png"))] == [sha(f) for f in sorted(b.glob("frame_*.png"))]
    assert len({sha(f) for f in a.glob("frame_*.png")}) == 4  # y las imágenes cambian con el tiempo


def test_preview_canvas_and_export_canvas_give_identical_pixels(tmp_path):
    """Un <canvas> del documento (el que usa la vista previa) y el lienzo offscreen de la exportación: mismos píxeles."""
    times = [round(k * F / 10) for k in range(0, 21, 2)]
    out = render_frames(SceneJob(RICH, 640, 360, times, verify=True), tmp_path)
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["compared"] == len(times)
    assert report["mismatched_pixels"] == 0 and report["max_channel_diff"] == 0, report


def test_a_frame_is_a_pure_function_of_its_time(tmp_path):
    times = [0, F // 3, F, 3 * F // 2]
    seq = render_frames(SceneJob(RICH, 320, 180, times), tmp_path / "seq")
    for k, t in enumerate(times):
        alone = render_frames(SceneJob(RICH, 320, 180, [t]), tmp_path / f"alone{k}")
        assert sha(alone / "frame_000000.png") == sha(seq / f"frame_{k:06d}.png"), t


def test_frames_have_real_transparency_and_the_right_colors(tmp_path):
    s = scene(rect("r", x=0.5, y=0.5, width=0.5, height=0.5, fill="#336699"))
    out = render_frames(SceneJob(s, 320, 180, [0]), tmp_path)
    img = png_rgba(out / "frame_000000.png")
    assert img[2, 2, 3] == 0 and img[177, 317, 3] == 0  # fuera de la forma: transparente
    assert tuple(img[90, 160]) == (0x33, 0x66, 0x99, 255)
    filled = png_rgba(
        render_frames(SceneJob(scene(rect(), background="#10203040"), 64, 36, [0]), tmp_path / "bg")
        / "frame_000000.png"
    )
    assert filled[0, 0, 3] == 0x40  # fondo con su propio alfa


def test_animated_position_follows_the_keyframes_exactly(tmp_path):
    s = scene(rect("r", y=0.5, width=0.1, height=0.2, keys={"x": [{"t": 0, "v": 0.2}, {"t": 2 * F, "v": 0.8}]}))
    times = [0, F // 2, F, 3 * F // 2, 2 * F]
    out = render_frames(SceneJob(s, 400, 200, times), tmp_path)
    for k, t in enumerate(times):
        alpha = png_rgba(out / f"frame_{k:06d}.png")[..., 3]
        cx = float((np.nonzero(alpha.max(axis=0))[0]).mean())
        assert abs(cx - (0.2 + 0.6 * t / (2 * F)) * 400) < 1.0, (t, cx)


def test_text_uses_the_installed_fonts(tmp_path):
    def text_scene(family, style="Regular"):
        return scene(
            {
                "id": "t",
                "type": "text",
                "text": "Rápido",
                "font": family,
                "style": style,
                "size": 0.3,
                "color": "#ffffff",
            }
        )

    imgs = {}
    for family, style in (("Anton", "Regular"), ("Lato", "Regular"), ("Lato", "Bold")):
        out = render_frames(SceneJob(text_scene(family, style), 400, 150, [0]), tmp_path / f"{family}{style}")
        imgs[(family, style)] = png_rgba(out / "frame_000000.png")[..., 3]
    assert all(a.sum() > 5000 for a in imgs.values())  # el texto se dibujó
    assert (
        len({sha_arr for sha_arr in (hashlib.sha256(a.tobytes()).hexdigest() for a in imgs.values())}) == 3
    )  # fuentes distintas
    assert imgs[("Lato", "Bold")].sum() > imgs[("Lato", "Regular")].sum()  # la negrita tiene más tinta


def test_image_nodes_draw_the_media_file(tmp_path, media_files):
    s = scene({"id": "i", "type": "image", "src": "media:m1", "x": 0.5, "y": 0.5, "height": 1.0, "fit": "contain"})
    job = SceneJob(s, 640, 360, [0], assets={"media:m1": str(media_files["frame.png"])})
    out = render_frames(job, tmp_path)
    img = png_rgba(out / "frame_000000.png")[..., :3].astype(int)
    reference = png_rgba(media_files["frame.png"])[..., :3].astype(int)  # 640×360, el mismo tamaño
    assert np.abs(img - reference).mean() < 2.5


def test_wrapped_text_stays_inside_its_maximum_width(tmp_path):
    s = scene({"id": "t", "type": "text", "text": "una frase larga que debe partirse en varias líneas para caber", "size": 0.08,
               "max_width_frac": 0.4, "x": 0.5, "y": 0.5, "align": "center", "color": "#ffffff"})  # fmt: skip
    alpha = png_rgba(render_frames(SceneJob(s, 800, 400, [0]), tmp_path) / "frame_000000.png")[..., 3]
    cols = np.nonzero(alpha.max(axis=0))[0]
    assert (cols.max() - cols.min()) <= 0.4 * 800 + 4 and np.ptp(
        np.nonzero(alpha.max(axis=1))[0]
    ) > 0.15 * 400  # varias líneas


# ---- Exportación del proyecto con gráficos -------------------------------------------------------------------------------


def test_a_lower_third_is_composited_over_the_video_only_while_it_lasts(base, tmp_path):
    doc, _, _ = base
    plain, _, _ = export(doc, tmp_path / "plain")
    doc, _ = add_graphic(
        doc, "builtin.graphics.lower-third", start=SEC, duration=2 * SEC, name="Ada", role="Matemática"
    )
    path, report, plan = export(doc, tmp_path / "with")
    assert plan.summary["scene_clips"] == 1 and report["ok"]
    panel, accent = np.array([0x10, 0x18, 0x27]), np.array([0x1A, 0x73, 0xE8])
    y = int(0.84 * 360)
    x_panel, x_accent = int(0.06 * 640) + 120, int(0.06 * 640) + 3
    on = frame_rgb(path, 2.0).astype(int)
    off_before, off_after = frame_rgb(path, 0.5).astype(int), frame_rgb(path, 3.6).astype(int)
    ref = lambda t: frame_rgb(plain, t).astype(int)  # noqa: E731
    assert np.abs(on[y, x_panel] - panel).max() < 40 and np.abs(on[y, x_accent] - accent).max() < 14, (
        on[y, x_panel],
        on[y, x_accent],
    )
    assert np.abs(off_before - ref(0.5)).mean() < 1.5 and np.abs(off_after - ref(3.6)).mean() < 1.5


def test_scene_frames_are_cached_between_exports(base, tmp_path):
    doc, _, _ = base
    doc, _ = add_graphic(doc, "builtin.graphics.title", start=0, duration=SEC, text="Caché")
    calls = []

    def runner(cmd, timeout):
        calls.append(cmd)
        return gexport._run(cmd, timeout)  # noqa: SLF001

    for name in ("uno", "dos"):
        run_export(
            build_plan(doc, settings()),
            tmp_path / "exp",
            tmp_path / "tmp",
            name,
            scene_cache=tmp_path / "cache",
            scene_runner=runner,
        )
    assert len(calls) == 1  # el segundo reutiliza los fotogramas


def test_a_static_title_renders_one_frame_and_an_animated_one_renders_many(base, tmp_path):
    doc, _, _ = base
    doc, _ = edit(doc, op="graphic.add", start=0, duration=SEC, scene=scene(rect("r", x=0.3)))
    plan = build_plan(doc, settings())
    assert len(plan.scene_jobs[0].times) == 1
    doc, _ = add_graphic(doc, "builtin.graphics.title", start=2 * SEC, duration=SEC)
    plan = build_plan(doc, settings())
    assert [len(j.times) for j in plan.scene_jobs] == [1, 30]


def test_graphic_opacity_and_fades_apply_to_the_exported_scene(base, tmp_path):
    doc, _, _ = base
    plain, _, _ = export(doc, tmp_path / "plain")
    solid = scene(rect("r", x=0.5, y=0.5, width=0.6, height=0.6, fill="#ffffff"))
    doc, info = edit(doc, op="graphic.add", start=0, duration=3 * SEC, scene=solid)
    full, _, _ = export(doc, tmp_path / "full")
    doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params={"opacity": 0.5})
    half, _, _ = export(doc, tmp_path / "half")
    assert frame_rgb(full, 1.0)[180, 320].min() > 235  # blanco opaco
    expected = (frame_rgb(plain, 1.0)[180, 320].astype(int) + 255) / 2  # mitad vídeo, mitad blanco
    assert np.abs(frame_rgb(half, 1.0)[180, 320].astype(int) - expected).max() < 14
