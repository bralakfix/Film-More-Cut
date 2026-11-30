"""Color por la API (Fase 5): balance de blancos (cuentagotas y automático), presets, perfil HDR/Log del material y la LUT
binaria que usa la vista previa, comprobados con imágenes de color conocido."""

import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_color import COLS, ROWS, decode_frame, delta_e, ffmpeg_exe, make_patch_video  # noqa: F401
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.color import analysis, bake, grade, identity

pytestmark = pytest.mark.integration
H = {TOKEN_HEADER: "t"}
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    data = tmp_path_factory.mktemp("colorapi")
    app = create_app(Settings(token="t", data_dir=data, models_dir=data / "models"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def post(client, path, **body):
    r = client.post(path, json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


# ---- Balance de blancos: matemática ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cast",
    [
        (1.35, 1.0, 0.7),
        (0.75, 1.0, 1.3),
        (1.0, 1.0, 1.0),
        (1.1, 0.85, 1.1),
        (1.25, 1.0, 0.9),
    ],  # cálido, frío, neutro, magenta, ligero
)
def test_white_balance_makes_a_cast_gray_neutral(cast):
    """Un gris medio con dominante de color: la temperatura/matiz calculados lo dejan neutro (R≈G≈B)."""
    lin = 0.2 ** np.array([1.0, 1.0, 1.0]) * np.array(cast)
    patch = np.clip(lin, 0, 1) ** (1 / 2.4) * 255
    wb = analysis.wb_from_patch(patch)
    assert not wb["clamped"]
    out = grade(patch / 255.0, {"temperature": wb["temperature"], "tint": wb["tint"]}) * 255
    assert np.ptp(out) < 3.0, f"dominante {cast}: {out.round(1)} con {wb}"
    if cast == (1.0, 1.0, 1.0):
        assert wb["temperature"] == pytest.approx(0, abs=0.5) and wb["tint"] == pytest.approx(0, abs=0.5)
    # Una escena cálida pide enfriar (temperatura negativa) y una fría, calentar
    if cast[0] > 1.2:
        assert wb["temperature"] < 0
    if cast[0] < 0.8:
        assert wb["temperature"] > 0


def test_white_balance_accounts_for_the_current_grade_and_clamps():
    patch = np.array([200.0, 170.0, 130.0])
    plain = analysis.wb_from_patch(patch)
    with_exposure = analysis.wb_from_patch(patch, {"exposure": 0.5, "contrast": 10})
    assert with_exposure["temperature"] == pytest.approx(plain["temperature"], abs=8)  # el resto del color no lo rompe
    extreme = analysis.wb_from_patch(np.array([250.0, 90.0, 10.0]))
    assert extreme["clamped"] and abs(extreme["temperature"]) <= 100 and abs(extreme["tint"]) <= 100


def test_gray_world_ignores_black_blown_out_and_saturated_pixels():
    rng = np.random.default_rng(4)
    scene = (rng.random((60, 80, 3)) * 80 + 90).astype(np.uint8)  # medios con ruido
    scene[:10] = 0  # negro
    scene[10:20] = 255  # quemado
    scene[20:30, :, 0] = 255
    scene[20:30, :, 1:] = 0  # rojo puro, muy saturado
    patch = analysis.gray_world_patch(scene)
    assert 100 < patch.mean() < 160 and np.ptp(patch) < 8  # solo cuentan los medios neutros


# ---- Balance de blancos: API --------------------------------------------------------------------------------


def cast_video(tmp_path: Path) -> Path:
    """Escena con dominante cálida: tonos variados multiplicados por una ganancia (R×1,25, B×0,75) y un parche gris."""
    w, h = 640, 480
    rng = np.random.default_rng(8)
    base = np.clip(rng.normal(0.45, 0.18, (h // 8, w // 8, 3)), 0.05, 0.95)
    base = np.repeat(np.repeat(base, 8, axis=0), 8, axis=1)
    base[200:280, 280:360] = 0.45  # parche gris neutro de referencia
    lin = base**2.4 * np.array([1.25, 1.0, 0.75])
    img = (np.clip(lin, 0, 1) ** (1 / 2.4) * 255).astype(np.uint8)
    raw = tmp_path / "cast.rgb"
    raw.write_bytes(img.tobytes())
    out = tmp_path / "cast.mp4"
    subprocess.run(
        [ffmpeg_exe(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-framerate", "30", "-stream_loop", "-1",
         "-i", str(raw), "-vf", "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p",
         "-c:v", "libx264", "-crf", "0", "-t", "2", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", str(out)],
        check=True,
    )  # fmt: skip
    return out


@pytest.fixture
def cast_project(client, tmp_path):
    post(client, "/api/projects", name="Color")
    video = cast_video(tmp_path)
    r = post(client, "/api/project/media/import", paths=[str(video)])
    media_id = r["imported"][0]["id"]
    cid = post(client, "/api/project/edit", op="clip.add", media_id=media_id, start=0)["info"]["clip_id"]
    return {"media": media_id, "clip": cid, "video": video}


def neutrality(client, project, tmp_path, params):
    """Máxima diferencia R/G/B del parche gris tras aplicar el color (en el archivo exportado)."""
    from timeline_helpers import edit as _  # noqa: F401

    from vedit_engine.render import ExportSettings, build_plan, run_export

    doc = client.get("/api/project", headers=H).json()["document"]
    clip = doc["timeline"]["tracks"][0]["clips"][0]
    clip["params"] = {"color": params}
    plan = build_plan(
        doc, ExportSettings(width=640, height=480, fps=None, encoder="libx264", quality="high", fit="contain")
    )
    path = run_export(plan, tmp_path / "exp", tmp_path / "tmp", "wb")["path"]
    frame = decode_frame(Path(path))
    patch = frame[210:270, 290:350].reshape(-1, 3).mean(axis=0)
    return float(np.ptp(patch)), patch


def test_eyedropper_makes_the_picked_gray_neutral_in_the_exported_video(client, cast_project, tmp_path):
    before, _ = neutrality(client, cast_project, tmp_path, {})
    assert before > 15, "la escena debe tener dominante de color"
    wb = post(client, "/api/color/white-balance", clip_id=cast_project["clip"], point={"x": 0.5, "y": 0.5}, radius=0.03)
    assert wb["method"] == "cuentagotas" and wb["temperature"] < -10 and not wb["clamped"]  # enfría la dominante cálida
    after, patch = neutrality(client, cast_project, tmp_path, {"temperature": wb["temperature"], "tint": wb["tint"]})
    assert after < 4.0, f"parche tras el cuentagotas: {patch.round(1)} (antes ptp {before:.1f})"


def test_auto_white_balance_reduces_the_cast(client, cast_project, tmp_path):
    before, _ = neutrality(client, cast_project, tmp_path, {})
    wb = post(client, "/api/color/white-balance", clip_id=cast_project["clip"], time=SEC)
    assert wb["method"] == "automático" and wb["temperature"] < -10
    after, patch = neutrality(client, cast_project, tmp_path, {"temperature": wb["temperature"], "tint": wb["tint"]})
    assert after < before / 2.5, (
        f"el automático debe reducir la dominante: {before:.1f} → {after:.1f} ({patch.round(1)})"
    )


def test_white_balance_errors(client, cast_project):
    assert client.post("/api/color/white-balance", json={"clip_id": "nope"}, headers=H).status_code == 400
    assert client.post(
        "/api/color/white-balance", json={"clip_id": cast_project["clip"], "point": {"x": 0.5}}, headers=H
    ).status_code in (400, 422, 500)


# ---- LUT binaria para la vista previa ---------------------------------------------------------------------------


def test_lut_endpoint_returns_the_baked_table_in_texture_order(client):
    color = {"exposure": 0.5, "temperature": 30, "contrast": 20}
    r = client.post("/api/color/lut", json={"color": color}, headers=H)
    assert r.status_code == 200 and r.headers["x-lut-size"] == "33" and len(r.content) == 33**3 * 3 * 4
    data = np.frombuffer(r.content, dtype="<f4").reshape(33, 33, 33, 3)  # [azul, verde, rojo, canal]
    expected = np.transpose(bake(color), (2, 1, 0, 3))
    assert np.abs(data - expected).max() < 1e-6
    assert np.allclose(np.frombuffer(client.post("/api/color/lut", json={"color": {}}, headers=H).content, "<f4").reshape(33, 33, 33, 3),
                       np.transpose(identity(33), (2, 1, 0, 3)), atol=1e-6)  # fmt: skip
    assert client.post("/api/color/lut", json={"color": {"exposure": 9}}, headers=H).status_code == 400
    assert client.post("/api/color/lut", json={"color": {"lut": "no.cube"}}, headers=H).status_code == 400


# ---- Presets y perfil del material ------------------------------------------------------------------------------


def test_presets_builtin_user_and_camera_suggestions(client, cast_project):
    listing = client.get("/api/color/presets", headers=H).json()
    ids = {p["id"] for p in listing["presets"]}
    assert {"neutro", "calido", "frio", "vivido", "cine", "blanco-y-negro", "celular-natural"} <= ids
    assert all(p["builtin"] for p in listing["presets"]) and listing["suggested"] == []
    saved = post(
        client, "/api/color/presets", name="Mi look", color={"exposure": 0.3, "saturation": 12}, description="prueba"
    )
    assert saved["id"] == "mi-look"
    again = client.get("/api/color/presets", headers=H).json()["presets"]
    assert next(p for p in again if p["id"] == "mi-look")["builtin"] is False
    assert (
        post(client, "/api/color/presets", name="Cálido", color={})["id"] == "calido-personal"
    )  # no pisa los incluidos
    assert (
        client.post("/api/color/presets", json={"name": "x", "color": {"exposure": 99}}, headers=H).status_code == 400
    )
    assert client.post("/api/color/presets", json={"name": " ", "color": {}}, headers=H).status_code == 400
    assert client.delete("/api/color/presets/calido", headers=H).status_code == 400  # incluido: no se borra
    after = client.delete("/api/color/presets/mi-look", headers=H).json()["presets"]
    assert "mi-look" not in {p["id"] for p in after}
    client.delete("/api/color/presets/calido-personal", headers=H)
    # Con cámara reconocida se sugiere un perfil: se simula en la lista de metadatos del medio
    doc = client.get("/api/project", headers=H).json()["document"]
    doc["media"][0]["probe"]["camera"] = {"make": "Apple", "model": "iPhone 15"}
    ws = client.app.state.workspace
    with ws.lock:
        ws.project.document["media"][0]["probe"]["camera"] = {"make": "Apple", "model": "iPhone 15"}
    sug = client.get(f"/api/color/presets?media_id={cast_project['media']}", headers=H).json()["suggested"]
    assert sug == ["celular-natural"]


def test_profile_detection_hdr_log_and_sdr(client, cast_project):
    assert client.get(f"/api/color/media/{cast_project['media']}/profile", headers=H).json()["kind"] == "sdr"
    cases = {
        "hlg": ({"color_transfer": "arib-std-b67"}, {}, True),
        "pq": ({"color_transfer": "smpte2084"}, {}, True),
        "wide_gamut": ({"color_primaries": "bt2020"}, {}, False),
        "log_suspected": ({}, {"make": "Sony", "model": "ILCE-7M4 S-Log3"}, False),
    }
    for kind, (video, camera, tonemapped) in cases.items():
        p = analysis.detect_profile({"video": video, "camera": camera})
        assert p["kind"] == kind and p["tone_mapped"] is tonemapped and p["message"]
    assert analysis.detect_profile({"video": {}, "tags_blob": "Recorded in V-Log L"})["kind"] == "log_suspected"
    assert analysis.detect_profile({"video": {}, "camera": {"make": "GoPro"}})["kind"] == "sdr"
    assert (
        analysis.detect_profile({"video": {}})["needs_confirmation"]
        if "needs_confirmation" in analysis.detect_profile({"video": {}})
        else True
    )
    assert analysis.detect_profile({"video": {}, "tags_blob": "slog3"}).get("needs_confirmation") is True
    assert client.get("/api/color/media/nope/profile", headers=H).status_code == 404


def test_hdr_sources_are_tone_mapped_on_export(tmp_path):
    """Un video HLG se convierte a SDR BT.709: el resultado queda dentro de un rango razonable y distinto del trato ingenuo."""
    from timeline_helpers import edit, make_doc

    from vedit_engine.render import ExportSettings, build_plan, run_export

    hlg = tmp_path / "hlg.mp4"
    subprocess.run(
        [ffmpeg_exe(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:d=1,format=yuv420p10le", "-c:v", "libx265",
         "-pix_fmt", "yuv420p10le", "-x265-params", "colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc:log-level=error",
         "-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc", str(hlg)],
        check=True,
    )  # fmt: skip
    doc, ids = make_doc({"h": hlg}, ["h"])
    assert doc["media"][0]["probe"]["video"]["color_transfer"] == "arib-std-b67"
    doc, _ = edit(doc, op="clip.add", media_id=ids["h"], start=0)
    st = ExportSettings(width=640, height=360, fps=None, encoder="libx264", quality="high", fit="contain")
    plan = build_plan(doc, st)
    assert plan.summary["hdr_clips"] == 1 and "tonemap" in plan.filter_graph
    path = Path(run_export(plan, tmp_path / "e", tmp_path / "t", "hlg")["path"])
    frame = decode_frame(path)
    assert 40 < frame.mean() < 215 and frame.std() > 30
