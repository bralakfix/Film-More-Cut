"""Color (Fase 5): matemática de los ajustes, LUT .cube, y pruebas «golden» de la exportación real con FFmpeg: ΔE medio
entre lo que exporta FFmpeg y la referencia numérica de la misma tabla 3D (la que usa la vista previa)."""

import subprocess
from pathlib import Path

import numpy as np
import pytest
from timeline_helpers import edit, make_doc

from vedit_core.errors import VeditError
from vedit_engine import color
from vedit_engine.color import apply_lut, bake, grade, identity, is_identity, parse_cube, to_cube
from vedit_engine.color.model import curve_lut
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import TimelineError
from vedit_engine.timeline.validate import validate_params

FF = None


def ffmpeg_exe() -> str:
    return str(ffmpeg.find_ffmpeg().ffmpeg)


# ---- Matemática ----------------------------------------------------------------------------------------


def gray(v: float) -> np.ndarray:
    return np.array([v, v, v])


def test_defaults_are_the_identity():
    assert is_identity(None) and is_identity({}) and is_identity({"exposure": 0, "lut_strength": 1})
    assert not is_identity({"exposure": 0.1}) and not is_identity({"lut": "x.cube"})
    assert is_identity({"curve": [[0, 0], [1, 1]]}) and not is_identity({"curve": [[0, 0], [0.5, 0.7], [1, 1]]})
    rng = np.random.default_rng(1)
    px = rng.random((500, 3))
    assert np.allclose(grade(px, {}), px) and np.allclose(grade(px, None), px)


def test_exposure_works_in_linear_light():
    """+1 EV duplica la luz lineal: un gris de 0,5 (gamma 2,4) pasa de 0,1895 a 0,379 lineal."""
    out = grade(gray(0.5), {"exposure": 1.0})
    assert out[0] == pytest.approx((0.5**2.4 * 2) ** (1 / 2.4), abs=1e-9)
    assert grade(gray(0.5), {"exposure": -1.0})[0] == pytest.approx((0.5**2.4 / 2) ** (1 / 2.4), abs=1e-9)
    assert np.allclose(grade(gray(0.0), {"exposure": 3}), 0) and np.allclose(
        grade(gray(1.0), {"exposure": 3}), 1
    )  # recorta
    levels = np.linspace(0, 1, 50)[:, None] * np.ones(3)
    assert np.all(np.diff(grade(levels, {"exposure": 0.7})[:, 0]) >= 0)  # monótona


def test_contrast_pivots_on_mid_gray_and_saturation_on_luminance():
    assert grade(gray(0.5), {"contrast": 80})[0] == pytest.approx(0.5)
    assert grade(gray(0.7), {"contrast": 50})[0] == pytest.approx(0.8) and grade(gray(0.3), {"contrast": 50})[
        0
    ] == pytest.approx(0.2)
    assert grade(gray(0.7), {"contrast": -100})[0] == pytest.approx(0.5)
    c = np.array([0.8, 0.4, 0.2])
    luma = float(c @ np.array([0.2126, 0.7152, 0.0722]))
    assert np.allclose(grade(c, {"saturation": -100}), luma)  # sin color = gris de la misma luminancia
    assert grade(c, {"saturation": 50})[0] > c[0] and grade(c, {"saturation": 50})[2] < c[2]
    assert np.allclose(grade(gray(0.4), {"saturation": 100}), 0.4)  # un gris no cambia


def test_temperature_tint_shadows_and_highlights_act_where_they_should():
    warm, cool = grade(gray(0.5), {"temperature": 60}), grade(gray(0.5), {"temperature": -60})
    assert warm[0] > 0.5 > warm[2] and cool[2] > 0.5 > cool[0]
    magenta = grade(gray(0.5), {"tint": 60})
    assert magenta[1] < 0.5 < magenta[0] and magenta[1] < magenta[2]
    dark, mid, bright = gray(0.1), gray(0.5), gray(0.9)
    lift = {"shadows": 80}
    assert grade(dark, lift)[0] - 0.1 > 3 * (grade(bright, lift)[0] - 0.9 if grade(bright, lift)[0] > 0.9 else 1e-9)
    assert grade(bright, lift)[0] == pytest.approx(0.9, abs=0.01)  # las luces casi no se tocan con «sombras»
    assert grade(bright, {"highlights": -80})[0] < 0.9 - 0.05 and grade(dark, {"highlights": -80})[0] == pytest.approx(
        0.1, abs=0.01
    )
    assert grade(mid, {"shadows": 100, "highlights": 100})[0] > 0.5
    out = grade(
        np.random.default_rng(2).random((2000, 3)),
        {"exposure": 3, "contrast": 100, "saturation": 100, "shadows": 100, "highlights": 100},
    )
    assert out.min() >= 0 and out.max() <= 1


def test_curve_is_smooth_monotone_and_passes_through_its_points():
    pts = [[0, 0], [0.25, 0.15], [0.75, 0.85], [1, 1]]
    table = curve_lut(pts)
    assert table[0] == 0 and table[-1] == pytest.approx(1) and np.all(np.diff(table) >= -1e-12)
    for x, y in pts:
        assert table[round(x * (len(table) - 1))] == pytest.approx(y, abs=2e-3)
    assert grade(gray(0.25), {"curve": pts})[0] == pytest.approx(0.15, abs=2e-3)
    flat = curve_lut([[0, 0.2], [1, 0.2]])
    assert np.allclose(flat, 0.2)  # una curva plana no se «pasa» de rango


# ---- LUT y .cube -----------------------------------------------------------------------------------------------


def test_identity_lut_and_trilinear_interpolation():
    lut = identity(17)
    px = np.random.default_rng(3).random((300, 3))
    assert np.allclose(apply_lut(px, lut), px, atol=1e-12)
    inv = 1 - lut
    assert np.allclose(apply_lut(px, inv), 1 - px, atol=1e-12)  # interpolación exacta para funciones lineales
    assert np.allclose(apply_lut(np.array([[1.0, 1.0, 1.0], [0.0, 0.0, 0.0]]), inv), [[0, 0, 0], [1, 1, 1]])


def test_cube_roundtrip_and_errors():
    lut = bake({"exposure": 0.5, "saturation": 30, "contrast": 20}, size=9)
    back = parse_cube(to_cube(lut, "prueba"))
    assert back.shape == lut.shape and np.abs(back - lut).max() < 1e-6
    assert to_cube(lut).splitlines()[1] == "LUT_3D_SIZE 9"
    for bad in (
        "LUT_1D_SIZE 16\n0 0 0\n",
        "LUT_3D_SIZE 4\n0 0 0\n",
        "0 0 0\n",
        "LUT_3D_SIZE 2\nDOMAIN_MAX 2 2 2\n" + "0 0 0\n" * 8,
    ):
        with pytest.raises(VeditError):
            parse_cube(bad)
    # Comentarios y líneas en blanco se ignoran
    two = (
        '# hola\nTITLE "x"\nLUT_3D_SIZE 2\n\n'
        + "\n".join(f"{r} {g} {b}" for b in (0, 1) for g in (0, 1) for r in (0, 1))
        + "\n"
    )
    assert np.allclose(parse_cube(two), identity(2))


def test_color_params_are_validated():
    for bad in (
        {"exposure": 4},
        {"nope": 1},
        {"lut": "x.png"},
        {"curve": [[0, 0]]},
        {"curve": [[0.5, 0], [0.2, 1]]},
        {"saturation": True},
        {"lut_strength": 2},
        "rojo",
    ):
        with pytest.raises(TimelineError):
            validate_params({"color": bad})
    validate_params(
        {
            "color": {
                "exposure": 1.5,
                "temperature": -20,
                "curve": [[0, 0], [0.5, 0.6], [1, 1]],
                "lut": "a.cube",
                "lut_strength": 0.5,
            }
        }
    )
    assert color.validate({}) is None


# ---- Ruedas de color y HSL (Fase 12) ---------------------------------------------------------------------------------


def test_wheels_act_on_shadows_midtones_and_highlights():
    blacks, mids, whites = gray(0.02), gray(0.5), gray(0.98)
    lift = {"wheels": {"lift": [0.6, 0.6, 0.6]}}
    assert grade(blacks, lift)[0] > 0.15 and abs(grade(whites, lift)[0] - 0.98) < 0.02  # sube el negro, no el blanco
    gain = {"wheels": {"gain": [-0.6, -0.6, -0.6]}}
    assert grade(whites, gain)[0] < 0.75 and grade(blacks, gain)[0] < 0.02  # baja el blanco; el negro sigue negro
    gamma = {"wheels": {"gamma": [0.8, 0.8, 0.8]}}
    assert grade(mids, gamma)[0] > 0.62 and grade(whites, gamma)[0] > 0.97
    assert grade(gray(0.0), gamma)[0] == 0.0 and grade(blacks, gamma)[0] < 0.15  # el negro puro no se mueve
    warm = grade(mids, {"wheels": {"gamma": [0.5, 0, -0.5]}})  # rueda de medios hacia el naranja
    assert warm[0] > 0.55 > 0.45 > warm[2]
    assert np.allclose(grade(mids, {"wheels": {"lift": [0, 0, 0]}}), mids)
    assert is_identity({"wheels": {"gain": [0, 0, 0]}, "hsl": {"red": [0, 0, 0]}})
    assert not is_identity({"wheels": {"gain": [0.1, 0, 0]}})


def test_hsl_changes_only_its_band_and_never_grays():
    red, blue, gray_ = np.array([0.8, 0.1, 0.1]), np.array([0.1, 0.1, 0.8]), gray(0.5)
    desat = {"hsl": {"red": [0, -100, 0]}}
    out = grade(red, desat)
    assert out.max() - out.min() < 0.05  # rojo sin saturación: casi gris
    assert np.allclose(grade(blue, desat), blue, atol=1e-6) and np.allclose(grade(gray_, desat), gray_, atol=1e-6)
    shifted = grade(np.array([0.1, 0.8, 0.1]), {"hsl": {"green": [30, 0, 0]}})  # verde hacia el cian
    assert shifted[2] > 0.3 and shifted[0] < 0.15
    darker = grade(blue, {"hsl": {"blue": [0, 0, -100]}})
    assert darker[2] < 0.5 and np.allclose(grade(red, {"hsl": {"blue": [0, 0, -100]}}), red, atol=1e-6)
    weights = color.model.hsl_weights(np.array([0.0, 15.0, 45.0, 90.0, 330.0, 359.0]))
    assert np.allclose(weights.sum(axis=-1), 1.0)  # el reparto entre franjas vecinas no pierde ni suma de más
    assert weights[0, 0] == 1.0 and abs(weights[1, 0] - 0.5) < 1e-9  # a 15° (entre rojo y naranja), mitad y mitad


def test_wheel_and_hsl_params_are_validated():
    for bad in ({"wheels": {"lift": [2, 0, 0]}}, {"wheels": {"shadows": [0, 0, 0]}}, {"wheels": {}},
                {"hsl": {"rosa": [0, 0, 0]}}, {"hsl": {"red": [40, 0, 0]}}, {"hsl": {"red": [0, 0]}}):  # fmt: skip
        with pytest.raises(TimelineError):
            validate_params({"color": bad})
    validate_params({"color": {"wheels": {"lift": [0.1, 0, -0.1], "gain": [0, 0, 0.2]}, "hsl": {"orange": [-10, 20, 5]}}})


# ---- Golden con FFmpeg ---------------------------------------------------------------------------------------


W, H = 640, 480
COLS, ROWS = 8, 6
PATCHES = [
    (0, 0, 0), (255, 255, 255), (128, 128, 128), (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255),
    (255, 0, 255), (64, 64, 64), (192, 192, 192), (200, 120, 80), (60, 140, 200), (240, 200, 30), (20, 90, 40), (150, 40, 160),
    (30, 30, 30), (225, 225, 225), (100, 100, 100), (10, 200, 150), (250, 100, 100), (100, 100, 250), (180, 180, 60), (60, 180, 180),
    (180, 60, 180), (90, 45, 20), (250, 230, 210), (40, 60, 80), (120, 160, 80), (200, 200, 230), (15, 15, 45), (70, 70, 10),
    (128, 64, 32), (32, 64, 128), (64, 128, 32), (250, 250, 250), (20, 20, 20), (140, 140, 140), (230, 180, 150), (90, 120, 170),
    (170, 90, 120), (200, 220, 100), (50, 150, 100), (110, 70, 200), (255, 128, 0), (0, 128, 255), (128, 255, 0), (128, 0, 255),
]  # fmt: skip


def patch_image(w: int, h: int) -> np.ndarray:
    img = np.zeros((h, w, 3), np.uint8)
    pw, ph = w // COLS, h // ROWS
    for i, c in enumerate(PATCHES):
        y, x = divmod(i, COLS)
        img[y * ph : (y + 1) * ph, x * pw : (x + 1) * pw] = c
    return img


def centers(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    pw, ph = w // COLS, h // ROWS
    return np.array([img[y * ph + ph // 2, x * pw + pw // 2] for y in range(ROWS) for x in range(COLS)], dtype=float)


def make_patch_video(path: Path, w: int, h: int, matrix: str, tagged: bool, seconds: float = 1.0) -> Path:
    """Video de parches con colores conocidos codificado con la matriz indicada (con o sin etiquetas de color)."""
    raw = path.with_suffix(".rgb")
    raw.write_bytes(patch_image(w, h).tobytes())
    tags = (
        [
            "-colorspace",
            matrix,
            "-color_primaries",
            matrix if matrix != "bt709" else "bt709",
            "-color_trc",
            matrix if matrix != "bt709" else "bt709",
            "-color_range",
            "tv",
        ]
        if tagged
        else []
    )
    subprocess.run(
        [ffmpeg_exe(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-framerate", "30", "-stream_loop", "-1", "-i", str(raw),
         "-vf", f"scale=out_color_matrix={matrix}:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p"
         + (f",setparams=colorspace={matrix}:color_primaries={matrix}:color_trc={matrix}:range=tv" if tagged else ""),
         "-c:v", "libx264", "-crf", "0", "-t", str(seconds), *tags, str(path)],
        check=True,
    )  # fmt: skip
    return path


def decode_frame(path: Path, t: float = 0.3, matrix: str = "bt709") -> np.ndarray:
    """Fotograma del archivo como RGB 8 bits (conversión exacta con la matriz y el rango indicados)."""
    w, h = _size(path)
    out = subprocess.run(
        [ffmpeg_exe(), "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1", "-vf",
         f"scale=in_color_matrix={matrix}:in_range=tv:out_range=pc:flags=accurate_rnd+full_chroma_int,format=rgb24",
         "-f", "rawvideo", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(out, np.uint8).reshape(h, w, 3)


def _size(path: Path) -> tuple[int, int]:
    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffprobe), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    w, h = out.split(",")
    return int(w), int(h)


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    c = np.asarray(rgb, float) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = lin @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], axis=1)


def delta_e(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.linalg.norm(rgb_to_lab(a) - rgb_to_lab(b), axis=1)


def settings() -> ExportSettings:
    return ExportSettings(width=W, height=H, fps=None, encoder="libx264", quality="high", fit="contain")


def export_graded(
    tmp_path: Path, src: Path, color_params: dict | None, name: str, size: tuple[int, int] = (W, H)
) -> np.ndarray:
    doc, ids = make_doc({"p": src}, ["p"])
    doc, info = edit(doc, op="clip.add", media_id=ids["p"], start=0)
    if color_params is not None:
        doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params={"color": color_params})
    st = ExportSettings(width=size[0], height=size[1], fps=None, encoder="libx264", quality="high", fit="contain")
    plan = build_plan(doc, st)
    report = run_export(plan, tmp_path / "exp", tmp_path / "tmp", name)
    assert report["ok"], report["problems"]
    return decode_frame(Path(report["path"]))


@pytest.fixture(scope="module")
def hd_source(tmp_path_factory):
    d = tmp_path_factory.mktemp("colorsrc")
    return make_patch_video(d / "hd.mp4", W, H, "bt709", tagged=True)


GRADES = {
    "exposición +1": {"exposure": 1.0},
    "cálido y saturado": {"temperature": 50, "tint": -20, "saturation": 40},
    "contraste y sombras": {"contrast": 40, "shadows": 50, "highlights": -30},
    "frío apagado": {"temperature": -60, "saturation": -50, "exposure": -0.5},
    "curva": {"curve": [[0, 0], [0.3, 0.2], [0.7, 0.85], [1, 1]]},
    "ruedas": {"wheels": {"lift": [0.2, 0, -0.2], "gamma": [0, 0.2, 0], "gain": [-0.2, 0, 0.3]}},
    "hsl": {"hsl": {"red": [15, 40, 0], "blue": [0, -60, 20], "green": [-20, 0, -30]}},
    "todo": {
        "exposure": 0.4,
        "temperature": 20,
        "tint": 10,
        "shadows": 30,
        "highlights": -20,
        "contrast": 20,
        "saturation": 15,
    },
}


@pytest.mark.integration
def test_without_color_the_pipeline_preserves_the_source(tmp_path, hd_source):
    out = export_graded(tmp_path, hd_source, None, "plain")
    src = decode_frame(hd_source)
    de = delta_e(centers(out), centers(src))
    assert de.mean() < 1.0 and de.max() < 3.0, (de.mean(), de.max())


@pytest.mark.integration
@pytest.mark.parametrize("name", list(GRADES))
def test_exported_color_matches_the_reference_lut_within_delta_e(tmp_path, hd_source, name):
    """«Golden»: lo que exporta FFmpeg con `lut3d` coincide con la referencia numérica de la MISMA tabla (la que aplica la
    vista previa con WebGL). ΔE76 medio < 1,5 y máximo < 4 en 48 colores."""
    params = GRADES[name]
    out = centers(export_graded(tmp_path, hd_source, params, name.replace(" ", "_")))
    src = centers(decode_frame(hd_source))
    ref = apply_lut(src / 255.0, bake(params)) * 255.0
    de = delta_e(out, ref)
    # Umbral: ΔE76 medio < 1,5 (una diferencia apenas perceptible es ≈ 2,3) y máximo < 4: cuantización a 8 bits,
    # submuestreo de color 4:2:0 e interpolación de la tabla de 33 puntos.
    assert de.mean() < 1.5 and de.max() < 4.0, f"{name}: ΔE medio {de.mean():.2f}, máximo {de.max():.2f}"
    # y el ajuste cambia de verdad la imagen (no es una prueba vacía)
    assert delta_e(out, src).mean() > 1.5


@pytest.mark.integration
def test_user_lut_is_applied_and_mixed_by_strength(tmp_path, hd_source):
    inv = tmp_path / "invert.cube"
    inv.write_text(to_cube(1 - identity(17), "invertir"), encoding="utf-8")
    src = centers(decode_frame(hd_source))
    full = centers(export_graded(tmp_path, hd_source, {"lut": str(inv)}, "lutfull"))
    assert delta_e(full, 255 - src).mean() < 1.2
    half = centers(export_graded(tmp_path, hd_source, {"lut": str(inv), "lut_strength": 0.5}, "luthalf"))
    mid = np.full_like(src, 127.5)
    assert delta_e(half, mid).mean() < 4.0  # mitad entre la imagen y su negativo = gris medio
    with pytest.raises(VeditError):
        export_graded(tmp_path, hd_source, {"lut": str(tmp_path / "no-existe.cube")}, "x")


@pytest.mark.integration
def test_untagged_sources_are_interpreted_as_bt709_hd_and_bt601_sd(tmp_path):
    """Un video sin etiquetas de color: HD (≥ 720p) se interpreta como BT.709 y SD como BT.601; el resultado exportado
    conserva los colores originales. La interpretación se declara de forma explícita (setparams) para no depender de lo que FFmpeg suponga."""
    hd = make_patch_video(tmp_path / "hd_untagged.mp4", 1280, 720, "bt709", tagged=False)
    out = centers(export_graded(tmp_path, hd, None, "hd_untagged", (1280, 720)))
    ref = centers(patch_image(1280, 720))
    assert delta_e(out, ref).mean() < 1.5, "HD sin etiquetas: colores desplazados"
    sd = make_patch_video(tmp_path / "sd_untagged.mp4", 640, 360, "smpte170m", tagged=False)  # 360p: SD → BT.601
    out_sd = centers(export_graded(tmp_path, sd, None, "sd_untagged", (640, 360)))
    assert delta_e(out_sd, centers(patch_image(640, 360))).mean() < 1.5, "SD sin etiquetas: colores desplazados"


@pytest.mark.integration
def test_graded_clip_keeps_transparency_effects_and_black_bars_ungraded(tmp_path, hd_source):
    """El color solo toca la imagen del clip: el fondo negro del lienzo (barras) no se levanta con «sombras»."""
    doc, ids = make_doc({"p": hd_source}, ["p"])
    doc, info = edit(doc, op="clip.add", media_id=ids["p"], start=0)
    doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params={"color": {"shadows": 100}, "scale": 0.5})
    plan = build_plan(doc, settings())
    path = Path(run_export(plan, tmp_path / "e", tmp_path / "t", "bars")["path"])
    frame = decode_frame(path)
    assert frame[10, 10].max() <= 20  # esquina: lienzo negro intacto
    assert frame[H // 2, W // 2].max() > 0  # el centro es imagen del clip
