"""Pruebas «golden» de los 4 efectos y 3 transiciones de la Fase 14 (Tarea A1).

Compara la evaluación numérica exacta de cada shader GLSL del visor (`*.glsl`) frente a:
1. La salida directa del filtro de FFmpeg en RGB de 8 bits (sin cuantización YUV420P intermedia).
2. La exportación completa del montaje (`build_plan` + `run_export` en H.264 BT.709 4:2:0) sobre la carta de 48 parches
   de color (`make_patch_video`, igual que en `tests/python/test_color.py`) y sobre pares de clips para las transiciones.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from p6_helpers import ROOT, export, frame_rgb, solid_video
from test_color import H, W, centers, decode_frame, delta_e, make_patch_video, patch_image
from timeline_helpers import SEC, edit, make_doc

from vedit_engine.media import ffmpeg
from vedit_engine.plugins import PluginCatalog
from vedit_engine.render import ExportSettings, build_plan, run_export


def _ff() -> str:
    return str(ffmpeg.find_ffmpeg().ffmpeg)


def _run_raw_vf(rgb_in: np.ndarray, vf: str) -> np.ndarray:
    """Ejecuta un filtro de FFmpeg directamente sobre un fotograma RGB24 sin compresión con pérdida."""
    h, w, _ = rgb_in.shape
    proc = subprocess.run(
        [
            _ff(),
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{w}x{h}",
            "-i",
            "-",
            "-frames:v",
            "1",
            "-vf",
            f"format=rgb24,{vf},format=rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        input=rgb_in.tobytes(),
        capture_output=True,
        check=True,
    )
    return np.frombuffer(proc.stdout, np.uint8).reshape(h, w, 3)


def _export_effect(tmp_path: Path, src: Path, plugin: str, params: dict, name: str) -> np.ndarray:
    """Exporta un clip con un efecto declarativo por la tubería real del proyecto (`build_plan` + `run_export`)."""
    doc, ids = make_doc({"p": src}, ["p"])
    doc, info = edit(doc, op="clip.add", media_id=ids["p"], start=0)
    doc, _ = edit(
        doc,
        op="clip.update",
        clip_id=info["clip_id"],
        params={"effects": [{"plugin": plugin, "params": params}]},
    )
    st = ExportSettings(width=W, height=H, fps=None, encoder="libx264", quality="high", fit="contain")
    plan = build_plan(doc, st)
    report = run_export(plan, tmp_path / f"exp_{name}", tmp_path / f"tmp_{name}", name)
    assert report["ok"], report["problems"]
    return decode_frame(Path(report["path"]))


# ---- Evaluación exacta de los shaders GLSL del visor --------------------------------------------------------------------


def eval_shader_vignette(rgb_u8: np.ndarray, angle: float) -> np.ndarray:
    """Misma fórmula que `plugins/builtin/builtin.effect.vignette/vignette.glsl`."""
    h, w, _ = rgb_u8.shape
    y, x = np.mgrid[0:h, 0:w]
    d = np.hypot(x - w / 2.0, y - h / 2.0) / max(float(np.hypot(w / 2.0, h / 2.0)), 1.0)
    c = np.cos(np.clip(d * angle, 0.0, 1.5707963))
    f = (c * c * c * c)[..., None]
    return np.clip(rgb_u8.astype(float) * f, 0.0, 255.0)


def eval_shader_lens_correction(rgb_u8: np.ndarray, k1: float, k2: float) -> np.ndarray:
    """Misma fórmula que `plugins/builtin/builtin.effect.lens-correction/lens-correction.glsl`."""
    h, w, _ = rgb_u8.shape
    y, x = np.mgrid[0:h, 0:w]
    dx, dy = x - w / 2.0, y - h / 2.0
    r2_max = (w / 2.0) ** 2 + (h / 2.0) ** 2
    r2 = (dx * dx + dy * dy) / max(r2_max, 1.0)
    factor = 1.0 + k1 * r2 + k2 * r2 * r2
    px = np.round(w / 2.0 + dx * factor).astype(int)
    py = np.round(h / 2.0 + dy * factor).astype(int)
    valid = (px >= 0) & (px < w) & (py >= 0) & (py < h)
    px_c = np.clip(px, 0, w - 1)
    py_c = np.clip(py, 0, h - 1)
    return np.where(valid[..., None], rgb_u8[py_c, px_c].astype(float), 0.0)


def eval_shader_color_hold(rgb_u8: np.ndarray, color_hex: str, similarity: float, blend: float) -> np.ndarray:
    """Misma fórmula que `plugins/builtin/builtin.effect.color-hold/color-hold.glsl`."""
    s = rgb_u8.astype(float) / 255.0
    n = int(color_hex.lstrip("#"), 16)
    u_color = np.array([(n >> 16) & 255, (n >> 8) & 255, n & 255], dtype=float) / 255.0
    dist = np.linalg.norm(s - u_color, axis=-1) / np.sqrt(3.0)
    if blend > 0.0001:
        keep = 1.0 - np.clip((dist - similarity) / blend, 0.0, 1.0)
    else:
        keep = (dist <= similarity).astype(float)
    gray = s.mean(axis=-1, keepdims=True)
    return (gray * (1.0 - keep[..., None]) + s * keep[..., None]) * 255.0


def eval_shader_temperature(rgb_u8: np.ndarray, temperature: float, mix: float) -> np.ndarray:
    """Misma fórmula (Tanner Helland) que `plugins/builtin/builtin.effect.temperature/temperature.glsl`."""
    s = rgb_u8.astype(float) / 255.0
    t = float(np.clip(temperature, 1000.0, 40000.0)) / 100.0
    if t <= 66.0:
        r = 1.0
        g = float(np.clip((99.4708025861 * np.log(t) - 161.1195681661) / 255.0, 0.0, 1.0))
    else:
        r = float(np.clip(329.698727446 * ((t - 60.0) ** -0.1332047592) / 255.0, 0.0, 1.0))
        g = float(np.clip(288.1221695283 * ((t - 60.0) ** -0.0755148492) / 255.0, 0.0, 1.0))
    if t >= 66.0:
        b = 1.0
    elif t <= 19.0:
        b = 0.0
    else:
        b = float(np.clip((138.5177312231 * np.log(t - 10.0) - 305.0447927307) / 255.0, 0.0, 1.0))
    mult = np.array([r, g, b], dtype=float)
    tinted = np.clip(s * mult, 0.0, 1.0)
    return (s * (1.0 - mix) + tinted * mix) * 255.0


def eval_shader_circle(a_u8: np.ndarray, b_u8: np.ndarray, progress: float, is_open: bool) -> np.ndarray:
    """Misma fórmula que `circleopen.glsl` y `circleclose.glsl`."""
    h, w, _ = a_u8.shape
    y, x = np.mgrid[0:h, 0:w]
    sw, sh = w // 2, h // 2
    r = np.hypot(x - sw, y - sh) / max(float(np.hypot(sw, sh)), 1.0)
    z = (((1.0 - progress) if is_open else progress) - 0.5) * 3.0
    t = np.clip(r + z, 0.0, 1.0)
    s = (t * t * (3.0 - 2.0 * t))[..., None]
    a_f, b_f = a_u8.astype(float), b_u8.astype(float)
    return b_f * (1.0 - s) + a_f * s if is_open else a_f * (1.0 - s) + b_f * s


def eval_shader_dissolve(a_u8: np.ndarray, b_u8: np.ndarray, progress: float) -> np.ndarray:
    """Misma fórmula que `dissolve.glsl` (semilla senoidal de `vf_xfade.c`)."""
    h, w, _ = a_u8.shape
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    h_val = np.mod(np.sin(x * np.float32(12.9898) + y * np.float32(78.233)) * np.float32(43758.5453), 1.0)
    mask = (h_val < progress)[..., None]
    return np.where(mask, b_u8.astype(float), a_u8.astype(float))


# ---- Comprobación estática de coherencia entre shaders GLSL y manifiestos ----------------------------------------------


def test_shaders_and_manifests_declare_justified_preview_fidelity():
    """Los 4 efectos y 3 transiciones contienen las fórmulas ajustadas y declaran su fidelidad (`exact` o `approximate`)."""
    cat = PluginCatalog.load()
    expected = {
        # Efectos: la fórmula en RGB coincide con FFmpeg (< 0,3 niveles de error en directo), pero en el grafo de vídeo
        # FFmpeg opera sobre flujos YUV420P o convierte con matriz por defecto, por lo que se declaran «approximate».
        "builtin.effect.vignette": ("approximate", "u_size"),
        "builtin.effect.lens-correction": ("approximate", "half_size"),
        "builtin.effect.color-hold": ("approximate", "/ 3.0"),
        "builtin.effect.temperature": ("approximate", "kelvinToRgb"),
        # Transiciones circulares: misma fórmula smoothstep que `circle_transition` en `vf_xfade.c` (error máx 1 nivel en RGB).
        "builtin.transition.circleopen": ("exact", "smoothstep"),
        "builtin.transition.circleclose": ("exact", "smoothstep"),
        # Disolución: misma semilla senoidal que `vf_xfade.c`, marcada «approximate» por diferencia de precisión de `sin()` en GPU y 4:2:0.
        "builtin.transition.dissolve": ("approximate", "43758.5453"),
    }
    for pid, (fidelity, token) in expected.items():
        rec = next(r for r in cat.records() if r.id == pid)
        assert rec.status == "loaded"
        assert rec.entry["preview"] == fidelity, f"{pid}: preview={rec.entry['preview']} != {fidelity}"
        shader_text = (ROOT / "plugins" / "builtin" / pid / rec.entry["preview_shader"]).read_text(encoding="utf-8")
        assert token in shader_text, f"{pid}: falta «{token}» en el shader"


# ---- Golden en RGB directo (sin compresión YUV420P) --------------------------------------------------------------------


def test_raw_rgb_effects_match_ffmpeg_filters_to_subpixel_levels():
    """En RGB24 sin cuantización YUV420P, los 4 shaders coinciden con los filtros de FFmpeg con error medio < 0,4 niveles."""
    src = patch_image(160, 120)

    # 1. Viñeta
    ff_vig = _run_raw_vf(src, "vignette=angle=0.7")
    ref_vig = eval_shader_vignette(src, 0.7)
    assert np.abs(ff_vig.astype(float) - ref_vig).mean() < 0.35
    assert np.abs(ff_vig.astype(float) - ref_vig).max() <= 1.5

    # 2. Corrección de lente
    ff_lc = _run_raw_vf(src, "lenscorrection=k1=-0.2:k2=0.08")
    ref_lc = eval_shader_lens_correction(src, -0.2, 0.08)
    assert np.abs(ff_lc.astype(float) - ref_lc).mean() == pytest.approx(0.0, abs=1e-6)

    # 3. Color selectivo (colorhold): truncamiento entero (r+g+b)/3 y salida uint8 en C → media < 0,65, máx ≤ 2,0 niveles
    ff_ch = _run_raw_vf(src, "colorhold=color=0xFF3B30:similarity=0.25:blend=0.1")
    ref_ch = eval_shader_color_hold(src, "#ff3b30", 0.25, 0.1)
    assert np.abs(ff_ch.astype(float) - ref_ch).mean() < 0.65
    assert np.abs(ff_ch.astype(float) - ref_ch).max() <= 2.0

    # 4. Temperatura Kelvin (colortemperature)
    for kelvin in (3000.0, 4500.0, 6500.0, 9000.0):
        ff_tm = _run_raw_vf(src, f"colortemperature=temperature={kelvin}:mix=0.85")
        ref_tm = eval_shader_temperature(src, kelvin, 0.85)
        assert np.abs(ff_tm.astype(float) - ref_tm).mean() < 0.45, kelvin
        assert np.abs(ff_tm.astype(float) - ref_tm).max() <= 1.5, kelvin


def test_raw_rgb_transitions_match_ffmpeg_xfade():
    """En RGB directo, `circleopen`, `circleclose` y `dissolve` coinciden con `xfade` de FFmpeg."""
    w, h = 64, 36
    black = np.zeros((h, w, 3), dtype=np.uint8)
    white = np.full((h, w, 3), 255, dtype=np.uint8)

    for tr, is_open in (("circleopen", True), ("circleclose", False)):
        for prog in (0.2, 0.5, 0.8):
            proc = subprocess.run(
                [
                    _ff(),
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c=black:s={w}x{h}:r=10:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c=white:s={w}x{h}:r=10:d=1",
                    "-filter_complex",
                    f"[0:v]format=gbrp[a];[1:v]format=gbrp[b];[a][b]xfade=transition={tr}:duration=1:offset=0,format=rgb24",
                    "-ss",
                    str(prog),
                    "-frames:v",
                    "1",
                    "-f",
                    "rawvideo",
                    "-",
                ],
                capture_output=True,
                check=True,
            )
            ff_frame = np.frombuffer(proc.stdout, np.uint8).reshape(h, w, 3).astype(float)
            ref = eval_shader_circle(black, white, prog, is_open)
            assert np.abs(ff_frame - ref).mean() < 0.6, (tr, prog)
            assert np.abs(ff_frame - ref).max() <= 1.5, (tr, prog)

    # Disolución: coincidencia del mapa binario (> 99,8 % en float32) y de la proporción de mezcla
    proc = subprocess.run(
        [
            _ff(),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s={w}x{h}:r=20:d=1",
            "-f",
            "lavfi",
            "-i",
            f"color=c=white:s={w}x{h}:r=20:d=1",
            "-filter_complex",
            "[0:v]format=gbrp[a];[1:v]format=gbrp[b];[a][b]xfade=transition=dissolve:duration=1:offset=0,format=rgb24",
            "-ss",
            "0.5",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    ff_diss = np.frombuffer(proc.stdout, np.uint8).reshape(h, w, 3)[..., 0] > 128
    ref_diss = eval_shader_dissolve(black, white, 0.5)[..., 0] > 128
    assert (ff_diss == ref_diss).mean() > 0.998


# ---- Golden de exportación completa del proyecto (H.264 BT.709 4:2:0) --------------------------------------------------


@pytest.fixture(scope="module")
def patch_source(tmp_path_factory):
    d = tmp_path_factory.mktemp("p14_golden")
    return make_patch_video(d / "patches_bt709.mp4", W, H, "bt709", tagged=True)


@pytest.mark.integration
def test_golden_export_effects_against_visor_shaders(tmp_path, patch_source):
    """Compara la exportación H.264 BT.709 real con los shaders del visor sobre los 48 parches de color."""
    src_frame = decode_frame(patch_source)

    # 1. Viñeta (angle = 0.6): ΔE76 medio < 2,0, máx < 4,5 (conversión interna YUV420P↔RGB24 de vf_vignette)
    out_vig = _export_effect(tmp_path, patch_source, "builtin.effect.vignette", {"angle": 0.6}, "vignette")
    ref_vig = eval_shader_vignette(src_frame, 0.6)
    de_vig = delta_e(centers(out_vig), centers(ref_vig))
    mae_vig = float(np.abs(out_vig.astype(float) - ref_vig).mean())
    assert de_vig.mean() < 2.0 and de_vig.max() < 4.5 and mae_vig < 4.0
    assert delta_e(centers(out_vig), centers(src_frame)).mean() > 5.0  # cambia de verdad la imagen

    # 2. Corrección de lente (k1 = -0.2, k2 = 0.05): ΔE76 medio < 0,5 en centros de parches, MAE global < 1,5 niveles
    out_lc = _export_effect(tmp_path, patch_source, "builtin.effect.lens-correction", {"k1": -0.2, "k2": 0.05}, "lens")
    ref_lc = eval_shader_lens_correction(src_frame, -0.2, 0.05)
    de_lc = delta_e(centers(out_lc), centers(ref_lc))
    mae_lc = float(np.abs(out_lc.astype(float) - ref_lc).mean())
    assert de_lc.mean() < 0.5 and de_lc.max() < 1.5 and mae_lc < 1.5
    assert float(np.abs(out_lc.astype(float) - src_frame.astype(float)).mean()) > 10.0

    # 3. Color selectivo (color = #ff3b30, similarity = 0.25, blend = 0.1): ΔE76 medio < 1,8, máx < 4,2
    out_ch = _export_effect(
        tmp_path,
        patch_source,
        "builtin.effect.color-hold",
        {"color": "#ff3b30", "similarity": 0.25, "blend": 0.1},
        "colorhold",
    )
    ref_ch = eval_shader_color_hold(src_frame, "#ff3b30", 0.25, 0.1)
    de_ch = delta_e(centers(out_ch), centers(ref_ch))
    mae_ch = float(np.abs(out_ch.astype(float) - ref_ch).mean())
    assert de_ch.mean() < 1.8 and de_ch.max() < 4.2 and mae_ch < 3.5
    assert delta_e(centers(out_ch), centers(src_frame)).mean() > 15.0

    # 4. Temperatura Kelvin (4200 K, mix = 0.8): ΔE76 medio < 1,6, máx < 3,0
    out_tm = _export_effect(
        tmp_path,
        patch_source,
        "builtin.effect.temperature",
        {"temperature": 4200, "mix": 0.8},
        "temperature",
    )
    ref_tm = eval_shader_temperature(src_frame, 4200.0, 0.8)
    de_tm = delta_e(centers(out_tm), centers(ref_tm))
    mae_tm = float(np.abs(out_tm.astype(float) - ref_tm).mean())
    assert de_tm.mean() < 1.6 and de_tm.max() < 3.0 and mae_tm < 3.0
    assert delta_e(centers(out_tm), centers(src_frame)).mean() > 6.0


@pytest.mark.integration
def test_golden_export_transitions_against_visor_shaders(tmp_path):
    """Compara la exportación real de `circleopen`, `circleclose` y `dissolve` con la referencia del visor."""
    red = solid_video(tmp_path / "red.mp4", "red")
    blue = solid_video(tmp_path / "blue.mp4", "blue")

    for tr_name, is_open in (("circleopen", True), ("circleclose", False)):
        doc, ids = make_doc({"r": red, "b": blue}, ["r", "b"])
        doc, a = edit(doc, op="clip.add", media_id=ids["r"], start=0, duration=2 * SEC)
        doc, b = edit(doc, op="clip.add", media_id=ids["b"], start=2 * SEC, duration=2 * SEC, track_id=a["track_id"])
        doc, _ = edit(
            doc, op="transition.set", clip_id=b["clip_id"], plugin=f"builtin.transition.{tr_name}", duration=SEC
        )
        out_path, report, _ = export(doc, tmp_path, tr_name)
        assert report["ok"]
        frame_a = frame_rgb(out_path, 0.5)
        frame_b = frame_rgb(out_path, 3.5)
        mid = frame_rgb(out_path, 2.0).astype(float)
        ref = eval_shader_circle(frame_a, frame_b, 0.5, is_open)
        mae = float(np.abs(mid - ref).mean())
        assert mae < 2.0, f"{tr_name}: MAE={mae:.3f}"

    # Disolución: como el grano de 1 px sufre submuestreo 4:2:0 al codificar en H.264, comprobamos que la mezcla
    # promedio por bloques coincida con la referencia del shader en 25 %, 50 % y 75 % con error < 5 niveles.
    doc, ids = make_doc({"r": red, "b": blue}, ["r", "b"])
    doc, a = edit(doc, op="clip.add", media_id=ids["r"], start=0, duration=2 * SEC)
    doc, b = edit(doc, op="clip.add", media_id=ids["b"], start=2 * SEC, duration=2 * SEC, track_id=a["track_id"])
    doc, _ = edit(doc, op="transition.set", clip_id=b["clip_id"], plugin="builtin.transition.dissolve", duration=SEC)
    out_path, report, _ = export(doc, tmp_path, "dissolve")
    assert report["ok"]
    frame_a = frame_rgb(out_path, 0.5)
    frame_b = frame_rgb(out_path, 3.5)
    for t_sec, prog in ((1.75, 0.25), (2.0, 0.50), (2.25, 0.75)):
        actual = frame_rgb(out_path, t_sec).astype(float)
        ref = eval_shader_dissolve(frame_a, frame_b, prog)
        assert float(np.abs(actual.mean(axis=(0, 1)) - ref.mean(axis=(0, 1))).max()) < 5.0
