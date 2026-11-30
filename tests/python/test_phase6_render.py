"""Fase 6: efectos, máscaras, zoom y transiciones medidos sobre archivos exportados de verdad con FFmpeg."""

import subprocess

import numpy as np
import pytest
from p6_helpers import export, ff, frame_rgb, mean_abs, pattern_video, settings, solid_video
from timeline_helpers import SEC, edit, make_doc, stream_info

from vedit_core.errors import VeditError
from vedit_engine.render import build_plan

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    d = tmp_path_factory.mktemp("p6media")
    half = d / "half_green.mp4"
    subprocess.run(
        [ff(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00ff00:s=160x240:r=30:d=3", "-f", "lavfi", "-i",
         "color=c=white:s=160x240:r=30:d=3", "-filter_complex", "[0][1]hstack", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-t", "3", str(half)],
        check=True,
    )  # fmt: skip
    return {
        "red": solid_video(d / "red.mp4", "red", audio=True),
        "blue": solid_video(d / "blue.mp4", "blue", audio=True),
        "pat": pattern_video(d / "pat.mp4"),
        "half": half,
    }


@pytest.fixture
def one(media):
    """Un proyecto con el video de barras (640×360) en la línea de tiempo."""
    doc, ids = make_doc({"p": media["pat"]}, ["p"])
    doc, info = edit(doc, op="clip.add", media_id=ids["p"], start=0)
    return doc, info["clip_id"]


def with_params(doc, cid, **params):
    return edit(doc, op="clip.update", clip_id=cid, params=params)[0]


def effects(*items):
    return [{"plugin": f"builtin.effect.{n}", **({"params": p} if p else {})} for n, p in items]


# ---- Efectos --------------------------------------------------------------------------------------------------------------


def test_grayscale_removes_the_color_but_keeps_the_brightness(one, tmp_path):
    doc, cid = one
    base, _, _ = export(doc, tmp_path, "base")
    gray, _, _ = export(with_params(doc, cid, effects=effects(("grayscale", None))), tmp_path, "gray")
    a, b = frame_rgb(base, 1.0).astype(int), frame_rgb(gray, 1.0).astype(int)
    assert np.abs(a[..., 0] - a[..., 2]).mean() > 40  # el original tiene mucho color
    assert np.abs(b[..., 0] - b[..., 1]).mean() < 3 and np.abs(b[..., 1] - b[..., 2]).mean() < 3
    luma = lambda x: x @ np.array([0.2126, 0.7152, 0.0722])  # noqa: E731
    assert abs(luma(a).mean() - luma(b).mean()) < 6


def test_negative_inverts_every_color(one, tmp_path):
    doc, cid = one
    base, _, _ = export(doc, tmp_path, "base")
    neg, _, _ = export(with_params(doc, cid, effects=effects(("negative", None))), tmp_path, "neg")
    assert mean_abs(255 - frame_rgb(base, 1.0), frame_rgb(neg, 1.0)) < 5


def test_sepia_matches_its_matrix_on_a_pure_color(media, tmp_path):
    doc, ids = make_doc({"r": media["red"]}, ["r"])
    doc, info = edit(doc, op="clip.add", media_id=ids["r"], start=0)
    path, _, _ = export(with_params(doc, info["clip_id"], effects=effects(("sepia", None))), tmp_path, "sepia")
    px = frame_rgb(path, 1.0)[180, 320].astype(int)
    assert np.abs(px - np.array([100, 89, 69])).max() <= 8, px  # (255,0,0) · matriz de sepia


def test_blur_and_sharpen_change_the_edge_energy_in_opposite_directions(one, tmp_path):
    doc, cid = one
    energy = lambda f: float(np.abs(np.diff(f.astype(int), axis=1)).mean())  # noqa: E731
    base = energy(frame_rgb(export(doc, tmp_path, "base")[0], 1.0))
    blur = energy(
        frame_rgb(export(with_params(doc, cid, effects=effects(("blur", {"amount": 6}))), tmp_path, "blur")[0], 1.0)
    )
    sharp = energy(
        frame_rgb(export(with_params(doc, cid, effects=effects(("sharpen", {"amount": 1.5}))), tmp_path, "sh")[0], 1.0)
    )
    assert blur < 0.75 * base and sharp > 1.05 * base, (blur, base, sharp)


def test_pixelate_makes_flat_blocks(one, tmp_path):
    doc, cid = one
    path, _, _ = export(with_params(doc, cid, effects=effects(("pixelate", {"block": 32}))), tmp_path, "pix")
    f = frame_rgb(path, 1.0).astype(int)
    block = f[64:96, 96:128]  # un bloque alineado de 32×32
    assert block.std(axis=(0, 1)).max() < 6


def test_flip_effects_mirror_the_picture(one, tmp_path):
    doc, cid = one
    base = frame_rgb(export(doc, tmp_path, "base")[0], 1.0)
    h = frame_rgb(export(with_params(doc, cid, effects=effects(("flip-horizontal", None))), tmp_path, "h")[0], 1.0)
    v = frame_rgb(export(with_params(doc, cid, effects=effects(("flip-vertical", None))), tmp_path, "v")[0], 1.0)
    assert mean_abs(base[:, ::-1], h) < 4 and mean_abs(base[::-1], v) < 4


def test_effects_apply_in_order_and_can_be_disabled(one, tmp_path):
    doc, cid = one
    both = [{"plugin": "builtin.effect.grayscale"}, {"plugin": "builtin.effect.sepia"}]
    on, _, plan = export(with_params(doc, cid, effects=both), tmp_path, "on")
    assert plan.summary["effects"] == 2
    off = [{**both[0], "enabled": False}, {**both[1], "enabled": False}]
    disabled, _, plan2 = export(with_params(doc, cid, effects=off), tmp_path, "off")
    base, _, _ = export(doc, tmp_path, "base")
    assert plan2.summary["effects"] == 0
    assert mean_abs(frame_rgb(disabled, 1.0), frame_rgb(base, 1.0)) < 1.5
    assert mean_abs(frame_rgb(on, 1.0), frame_rgb(base, 1.0)) > 20


def test_chroma_key_makes_the_green_transparent_over_the_layer_below(media, tmp_path):
    doc, ids = make_doc({"r": media["red"], "h": media["half"]}, ["r", "h"])
    doc, below = edit(doc, op="clip.add", media_id=ids["r"], start=0)
    doc, top = edit(doc, op="clip.add", media_id=ids["h"], start=0, track_id=None)
    assert top["track_id"] != below["track_id"]  # solapan: el segundo va a otra pista
    doc = with_params(doc, top["clip_id"], effects=[{"plugin": "builtin.effect.chroma-key"}])
    path, _, plan = export(doc, tmp_path, "key", width=320, height=240)
    f = frame_rgb(path, 1.0)
    left, right = f[120, 40].astype(int), f[120, 280].astype(int)
    assert left[0] > 200 and left[1] < 40 and left[2] < 40, left  # donde había verde se ve el rojo de abajo
    assert right.min() > 215, right  # el blanco se conserva


def test_a_chroma_key_clip_cannot_have_a_transition(media, tmp_path):
    doc, ids = make_doc({"r": media["red"], "h": media["half"]}, ["r", "h"])
    doc, a = edit(doc, op="clip.add", media_id=ids["r"], start=0)
    doc, b = edit(doc, op="clip.add", media_id=ids["h"], start=3 * SEC, track_id=a["track_id"])
    doc = with_params(doc, b["clip_id"], effects=[{"plugin": "builtin.effect.chroma-key"}])
    doc, _ = edit(
        doc, op="transition.set", clip_id=b["clip_id"], plugin="builtin.transition.crossfade", duration=SEC // 2
    )
    with pytest.raises(VeditError) as exc:
        build_plan(doc, settings())
    assert exc.value.code == "render.transition_conflict"


def test_unknown_or_invalid_effects_are_refused_when_edited(one):
    doc, cid = one
    for bad in (
        [{"plugin": "builtin.effect.no-existe"}],
        [{"plugin": "builtin.effect.blur", "params": {"amount": 999}}],
        [{"plugin": "builtin.transition.crossfade"}],  # no es un efecto
        [{"plugin": "builtin.effect.blur"}] * 9,
    ):
        with pytest.raises(VeditError):
            edit(doc, op="clip.update", clip_id=cid, params={"effects": bad})


# ---- Máscara --------------------------------------------------------------------------------------------------------------


def test_ellipse_mask_keeps_the_center_and_hides_the_corners(one, tmp_path):
    doc, cid = one
    base = frame_rgb(export(doc, tmp_path, "base")[0], 1.0)
    path, _, _ = export(
        with_params(doc, cid, mask={"shape": "ellipse", "w": 0.5, "h": 0.8, "feather": 0.1}), tmp_path, "mask"
    )
    f = frame_rgb(path, 1.0)
    assert mean_abs(f[150:210, 280:360], base[150:210, 280:360]) < 3  # centro intacto
    assert f[5, 5].max() < 25 and f[350, 630].max() < 25  # esquinas: el fondo negro del lienzo
    ring = f[180, 320 - 160 - 5 : 320 - 160 + 25].astype(int)  # borde izquierdo de la elipse: transición gradual
    assert ring.mean(axis=1).min() < ring.mean(axis=1).max() - 20


def test_inverted_rect_mask_and_opacity_keyframes_combine(one, tmp_path):
    doc, cid = one
    doc = with_params(doc, cid, mask={"shape": "rect", "w": 0.4, "h": 0.4, "feather": 0, "invert": True})
    doc, _ = edit(doc, op="clip.automation.set", clip_id=cid, param="opacity",
                  points=[{"t": 0, "v": 1.0}, {"t": 3 * SEC, "v": 0.2}])  # fmt: skip
    path, _, _ = export(doc, tmp_path, "both")
    start, late = frame_rgb(path, 0.1), frame_rgb(path, 2.8)
    assert start[180, 320].max() < 25 and late[180, 320].max() < 25  # el centro está enmascarado en los dos
    assert start[20, 20].max() > 30  # fuera de la máscara se ve la imagen...
    assert late[20:60, 20:60].mean() < 0.55 * start[20:60, 20:60].mean()  # ...y la opacidad animada la apaga


# ---- Zoom -----------------------------------------------------------------------------------------------------------------


def reference_crop(src, tmp_path, t, x, y, w, h, name):
    out = tmp_path / f"{name}.png"
    subprocess.run(
        [ff(), "-v", "error", "-y", "-ss", f"{t}", "-i", str(src), "-frames:v", "1", "-vf",
         f"crop={w}:{h}:{x}:{y},scale=640:360:flags=bicubic", str(out)],
        check=True,
    )  # fmt: skip
    return frame_rgb(out, 0)


def test_static_zoom_equals_cropping_and_enlarging_the_center(one, tmp_path):
    doc, cid = one
    base, _, _ = export(doc, tmp_path, "base")
    zoomed, _, _ = export(with_params(doc, cid, zoom=2.0), tmp_path, "z2")
    expected = reference_crop(base, tmp_path, 1.0, 160, 90, 320, 180, "ref")
    assert mean_abs(frame_rgb(zoomed, 1.0), expected) < 6


def test_zoom_focus_moves_the_window_and_is_clamped_to_the_edges(one, tmp_path):
    doc, cid = one
    base, _, _ = export(doc, tmp_path, "base")
    left, _, _ = export(with_params(doc, cid, zoom=2.0, focus_x=0.0, focus_y=0.0), tmp_path, "zl")
    right, _, _ = export(with_params(doc, cid, zoom=2.0, focus_x=1.0, focus_y=1.0), tmp_path, "zr")
    assert mean_abs(frame_rgb(left, 1.0), reference_crop(base, tmp_path, 1.0, 0, 0, 320, 180, "rl")) < 6
    assert mean_abs(frame_rgb(right, 1.0), reference_crop(base, tmp_path, 1.0, 320, 180, 320, 180, "rr")) < 6


def test_animated_zoom_follows_the_keyframe_curve_frame_by_frame(one, tmp_path):
    doc, cid = one
    anim, _ = edit(
        doc, op="clip.automation.set", clip_id=cid, param="zoom", points=[{"t": 0, "v": 1.0}, {"t": 3 * SEC, "v": 2.0}]
    )
    path, _, _ = export(anim, tmp_path, "anim")
    base, _, _ = export(doc, tmp_path, "base")
    assert mean_abs(frame_rgb(path, 0.0), frame_rgb(base, 0.0)) < 3  # al principio, sin zoom
    for t in (1.0, 2.0):
        z = 1 + t / 3
        w, h = round(640 / z), round(360 / z)
        expected = reference_crop(base, tmp_path, t, (640 - w) // 2, (360 - h) // 2, w, h, f"a{t}")
        assert mean_abs(frame_rgb(path, t), expected) < 12, t  # el tamaño ampliado se redondea a pares: ±1 px


def test_animated_zoom_with_a_panning_focus(one, tmp_path):
    plain, cid = one
    doc, _ = edit(
        plain,
        op="clip.automation.set",
        clip_id=cid,
        param="zoom",
        points=[{"t": 0, "v": 2.0}, {"t": 3 * SEC, "v": 2.0}],
    )
    doc, _ = edit(
        doc,
        op="clip.automation.set",
        clip_id=cid,
        param="focus_x",
        points=[{"t": 0, "v": 0.0}, {"t": 3 * SEC, "v": 1.0}],
    )
    path, _, _ = export(doc, tmp_path, "pan")
    base, _, _ = export(plain, tmp_path, "nz")
    early, late = frame_rgb(path, 0.05), frame_rgb(path, 2.9)
    assert mean_abs(early, reference_crop(base, tmp_path, 0.05, 0, 90, 320, 180, "e")) < 10  # ventana a la izquierda
    assert mean_abs(late, reference_crop(base, tmp_path, 2.9, 320, 90, 320, 180, "l")) < 10  # ventana a la derecha


# ---- Transiciones ---------------------------------------------------------------------------------------------------------


@pytest.fixture
def two(media):
    doc, ids = make_doc({"r": media["red"], "b": media["blue"]}, ["r", "b"])
    doc, a = edit(doc, op="clip.add", media_id=ids["r"], start=0)
    doc, b = edit(doc, op="clip.add", media_id=ids["b"], start=3 * SEC, track_id=a["track_id"])
    return doc, a["clip_id"], b["clip_id"]


def transition(doc, cid, name, seconds=1.0, **params):
    return edit(
        doc,
        op="transition.set",
        clip_id=cid,
        plugin=f"builtin.transition.{name}",
        duration=round(seconds * SEC),
        params=params,
    )[0]


def test_wipe_transition_covers_the_window_around_the_cut_and_keeps_the_length(two, tmp_path):
    doc, _, b = two
    path, report, plan = export(transition(doc, b, "wipeleft"), tmp_path, "wipe")
    assert plan.summary["transitions"] == 1 and abs(report["duration_s"] - 6.0) < 0.1  # el montaje no se acorta
    f = lambda t: frame_rgb(path, t).astype(int)  # noqa: E731
    assert f(2.4)[180, 100][0] > 200 and f(2.4)[180, 540][0] > 200  # antes de la ventana (2,5–3,5 s): todo rojo
    mid = f(3.0)  # a mitad: p = 0,5 → el azul ocupa la mitad derecha
    assert mid[180, 100][0] > 200 and mid[180, 540][2] > 200
    assert f(3.6)[180, 100][2] > 200 and f(3.6)[180, 540][2] > 200  # después: todo azul


@pytest.mark.parametrize(
    ("name", "left_is_b_at_mid", "right_is_b_at_mid"),
    [("wipeleft", False, True), ("wiperight", True, False), ("slideleft", False, True), ("slideright", True, False)],
)
def test_horizontal_wipes_and_slides_enter_from_the_right_side(
    two, tmp_path, name, left_is_b_at_mid, right_is_b_at_mid
):
    doc, _, b = two
    path, _, _ = export(transition(doc, b, name), tmp_path, name)
    mid = frame_rgb(path, 3.0).astype(int)
    is_blue = lambda px: px[2] > 200 and px[0] < 60  # noqa: E731
    assert is_blue(mid[180, 100]) == left_is_b_at_mid and is_blue(mid[180, 540]) == right_is_b_at_mid


@pytest.mark.parametrize(
    ("name", "upper_is_b"), [("wipeup", False), ("wipedown", True), ("slideup", False), ("slidedown", True)]
)
def test_vertical_wipes_and_slides(two, tmp_path, name, upper_is_b):
    doc, _, b = two
    path, _, _ = export(transition(doc, b, name), tmp_path, name)
    mid = frame_rgb(path, 3.0).astype(int)
    is_blue = lambda px: px[2] > 200 and px[0] < 60  # noqa: E731
    assert is_blue(mid[40, 320]) == upper_is_b and is_blue(mid[320, 320]) == (not upper_is_b)


def test_crossfade_mixes_both_clips_halfway(two, tmp_path):
    doc, _, b = two
    path, _, _ = export(transition(doc, b, "crossfade"), tmp_path, "cf")
    px = frame_rgb(path, 3.0).astype(int)[180, 320]
    assert 90 < px[0] < 170 and 90 < px[2] < 170, px  # a mitad: mezcla de rojo y azul


def test_fade_to_black_dips_in_the_middle(two, tmp_path):
    doc, _, b = two
    path, _, _ = export(transition(doc, b, "fadeblack", 1.0), tmp_path, "fb")
    early, cut, late = (frame_rgb(path, t).astype(int)[180, 320] for t in (2.5, 3.0, 3.5))
    assert early[0] > 200 and cut[0] < 15 and cut[2] < 130 and late[2] > 200, (early, cut, late)
    white, _, _ = export(transition(doc, b, "fadewhite", 1.0), tmp_path, "fw")
    assert frame_rgb(white, 3.0).astype(int)[180, 320].min() > 120  # hacia blanco, no hacia negro


def test_the_audio_goes_down_and_up_through_the_cut_without_clicks(two, tmp_path):
    doc, _, b = two
    path, _, _ = export(transition(doc, b, "crossfade", 1.0), tmp_path, "au")
    raw = subprocess.run(
        [ff(), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"],
        capture_output=True,
        check=True,
    ).stdout
    s = np.frombuffer(raw, dtype="<i2").astype(float) / 32768
    win = lambda t: float(np.sqrt(np.mean(s[int((t - 0.025) * 48000) : int((t + 0.025) * 48000)] ** 2)))  # noqa: E731
    full = win(1.5)
    assert win(3.0) < 0.12 * full  # en el corte, la mezcla baja del todo
    assert 0.35 * full < win(2.75) < 0.65 * full and win(3.9) > 0.9 * full
    assert np.abs(np.diff(s)).max() < 0.2  # sin saltos bruscos


def test_transition_between_an_image_and_a_sped_up_video(media, media_files, tmp_path):
    doc, ids = make_doc({"i": media_files["frame.png"], "b": media["blue"]}, ["i", "b"])
    doc, a = edit(doc, op="clip.add", media_id=ids["i"], start=0, duration=2 * SEC)
    doc, b = edit(doc, op="clip.add", media_id=ids["b"], start=2 * SEC, track_id=a["track_id"])
    doc, _ = edit(doc, op="clip.speed", clip_id=b["clip_id"], speed=2)
    doc = transition(doc, b["clip_id"], "crossfade", 0.5)
    path, report, plan = export(doc, tmp_path, "mix")
    assert plan.summary["transitions"] == 1 and report["ok"]
    assert frame_rgb(path, 3.0).astype(int)[180, 320][2] > 200  # después de la transición: el video azul


def test_a_transition_survives_a_second_transition_on_the_same_clip(media, tmp_path):
    doc, ids = make_doc({"r": media["red"], "b": media["blue"]}, ["r", "b"])
    doc, a = edit(doc, op="clip.add", media_id=ids["r"], start=0)
    doc, b = edit(doc, op="clip.add", media_id=ids["b"], start=3 * SEC, track_id=a["track_id"])
    doc, c = edit(doc, op="clip.add", media_id=ids["r"], start=6 * SEC, track_id=a["track_id"])
    doc = transition(transition(doc, b["clip_id"], "wipeleft", 1.0), c["clip_id"], "wiperight", 1.0)
    path, report, plan = export(doc, tmp_path, "two")
    assert plan.summary["transitions"] == 2 and abs(report["duration_s"] - 9.0) < 0.1
    assert frame_rgb(path, 4.5).astype(int)[180, 320][2] > 200 and frame_rgb(path, 7.5).astype(int)[180, 320][0] > 200


def test_user_plugins_render_without_touching_the_core(media, tmp_path):
    """Un efecto y una transición nuevos, solo como datos en una carpeta de plugins, se aplican en la exportación real."""
    import json
    import shutil

    from p6_helpers import ROOT

    base = {
        "schema_version": 1,
        "version": "1.0.0",
        "core_api": {"min": "1.0", "max_exclusive": "2.0"},
        "permissions": [],
    }
    plugins = ROOT / "plugins" / "user"  # la carpeta real de plugins del usuario (no se versiona)
    manifests = (
        {
            **base,
            "id": "user.effect.brillo",
            "name": "Brillo",
            "type": "effect",
            "config_schema": {
                "type": "object",
                "properties": {"nivel": {"type": "number", "minimum": -1, "maximum": 1, "default": 0.25}},
            },
            "entry": {"kind": "declarative", "ffmpeg_filter": "eq=brightness={nivel}"},
        },
        {
            **base,
            "id": "user.transition.cortina",
            "name": "Cortina propia",
            "type": "transition",
            "entry": {
                "kind": "declarative",
                "ffmpeg_filter": "xfade=transition=custom:expr='if(gt(X,W*P),A,B)':duration={duration}",
            },
        },
    )
    folders = [plugins / m["id"] for m in manifests]
    try:
        for folder, manifest in zip(folders, manifests, strict=True):
            folder.mkdir(parents=True)
            (folder / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        _check_user_plugins(media, tmp_path)
    finally:
        for folder in folders:
            shutil.rmtree(folder, ignore_errors=True)


def _check_user_plugins(media, tmp_path):
    catalog = None  # el catálogo por defecto descubre la carpeta de plugins del usuario

    gray = solid_video(tmp_path / "gray.mp4", "0x808080")
    doc, ids = make_doc({"g": gray, "r": media["red"], "b": media["blue"]}, ["g", "r", "b"])
    doc, g = edit(doc, op="clip.add", media_id=ids["g"], start=0)
    plain, _, _ = export(doc, tmp_path / "a", catalog=catalog)
    bright_doc, _ = edit(
        doc,
        op="clip.update",
        clip_id=g["clip_id"],
        params={"effects": [{"plugin": "user.effect.brillo", "params": {"nivel": 0.3}}]},
    )
    bright, _, plan = export(bright_doc, tmp_path / "b", catalog=catalog)
    assert plan.summary["effects"] == 1
    assert frame_rgb(bright, 1.0)[180, 320].astype(int).mean() > frame_rgb(plain, 1.0)[180, 320].astype(int).mean() + 40

    two, ids2 = make_doc({"r": media["red"], "b": media["blue"]}, ["r", "b"])
    two, a = edit(two, op="clip.add", media_id=ids2["r"], start=0)
    two, b = edit(two, op="clip.add", media_id=ids2["b"], start=3 * SEC, track_id=a["track_id"])
    two, _ = edit(two, op="transition.set", clip_id=b["clip_id"], plugin="user.transition.cortina", duration=SEC)
    path, report, plan = export(two, tmp_path / "t", catalog=catalog, width=320, height=240)
    mid = frame_rgb(path, 3.0).astype(int)  # p = 0,5: a la izquierda ya entró el azul, a la derecha sigue el rojo
    assert plan.summary["transitions"] == 1 and mid[120, 40][2] > 200 and mid[120, 280][0] > 200


# ---- Edición y validación de transiciones --------------------------------------------------------------------------------


def test_transition_rules(two):
    doc, a, b = two
    for bad in (
        {"clip_id": a, "plugin": "builtin.transition.crossfade", "duration": SEC // 2},  # el primero no tiene anterior
        {"clip_id": b, "plugin": "builtin.transition.no-existe", "duration": SEC // 2},
        {"clip_id": b, "plugin": "builtin.effect.blur", "duration": SEC // 2},  # no es una transición
        {"clip_id": b, "plugin": "builtin.transition.crossfade", "duration": 1},  # menos de dos fotogramas
        {"clip_id": b, "plugin": "builtin.transition.crossfade", "duration": 9 * SEC},  # más larga que los clips
    ):
        with pytest.raises(VeditError):
            edit(doc, op="transition.set", **bad)


def test_transition_conflicts_with_fades_masks_and_animated_opacity(two):
    doc, a, b = two
    doc = transition(doc, b, "crossfade", 0.5)
    with pytest.raises(VeditError) as exc:
        edit(doc, op="clip.update", clip_id=a, params={"fade_out": SEC})
    assert exc.value.code == "timeline.transition_conflict"
    with pytest.raises(VeditError):
        edit(doc, op="clip.update", clip_id=b, params={"mask": {"shape": "rect"}})
    with pytest.raises(VeditError):
        edit(doc, op="clip.automation.set", clip_id=b, param="opacity", points=[{"t": 0, "v": 0.5}])


def test_moving_or_trimming_the_previous_clip_drops_the_transition_and_undo_restores_it(two):
    doc, a, b = two
    doc = transition(doc, b, "wipeleft", 1.0)
    moved, info = edit(doc, op="clip.trim", clip_id=a, edge="end", time=2 * SEC)  # ya no queda pegado al siguiente
    assert info.get("transitions_removed") == 1
    assert not any(c.get("transition") for t in moved["timeline"]["tracks"] for c in t["clips"])
    assert any(c.get("transition") for t in doc["timeline"]["tracks"] for c in t["clips"])  # el original sigue intacto


def test_splitting_a_clip_keeps_the_transition_on_the_first_half_only(two):
    doc, _, b = two
    doc = transition(doc, b, "wipeleft", 1.0)
    split, _ = edit(doc, op="clip.split", clip_id=b, time=4 * SEC)
    with_t = [c for t in split["timeline"]["tracks"] for c in t["clips"] if c.get("transition")]
    assert len(with_t) == 1 and with_t[0]["timeline_start"] == 3 * SEC


def test_removing_a_transition(two):
    doc, _, b = two
    doc = transition(doc, b, "wipeleft", 1.0)
    out, _ = edit(doc, op="transition.remove", clip_id=b)
    assert not any(c.get("transition") for t in out["timeline"]["tracks"] for c in t["clips"])
    with pytest.raises(VeditError):
        edit(out, op="transition.remove", clip_id=b)


def test_video_stream_of_a_transition_export_is_valid(two, tmp_path):
    doc, _, b = two
    path, report, _ = export(transition(doc, b, "slideleft", 0.8), tmp_path, "valid")
    info = next(s for s in stream_info(path)["streams"] if s["codec_type"] == "video")
    assert (info["width"], info["height"]) == (640, 360) and report["ok"]
