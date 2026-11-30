"""Fase 9b · reencuadre por caras con YuNet REAL: detección, enlace en personas, cámara virtual (zoom + foco) y exportación.

Las caras son dibujos (óvalo con ojos, cejas, nariz y boca) con posición conocida en cada fotograma: YuNet las detecta y se
mide contra esa verdad. No son personas reales (ver las limitaciones en docs/ESTADO_MODULOS.md).
Requiere el modelo YuNet instalado en models\\vision; si falta, las pruebas que lo usan se omiten."""

import subprocess
import time
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC, edit, make_doc

from vedit_ai import vision
from vedit_ai.vision import faces
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine import reframe
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "models" / "vision" / "yunet-2023mar" / "face_detection_yunet_2023mar.onnx"
needs_model = pytest.mark.skipif(not MODEL.is_file(), reason="El modelo YuNet no está instalado")
H_ = {TOKEN_HEADER: "t"}
W, H, FPS = 1280, 720, 30
SKIN = (150, 180, 225)  # BGR


def draw_face(img, cx, cy, r, tone=SKIN):
    hair = (30, 40, 60)
    cv2.ellipse(img, (cx, cy - int(r * 0.15)), (int(r * 1.05), int(r * 1.15)), 0, 180, 360, hair, -1)
    cv2.ellipse(img, (cx, cy), (int(r * 0.85), r), 0, 0, 360, tone, -1)
    cv2.ellipse(img, (cx, cy - int(r * 0.45)), (int(r * 0.85), int(r * 0.55)), 0, 180, 360, hair, -1)
    for sx in (-1, 1):
        ex, ey = cx + sx * int(r * 0.35), cy - int(r * 0.1)
        cv2.ellipse(img, (ex, ey), (int(r * 0.17), int(r * 0.09)), 0, 0, 360, (245, 245, 245), -1)
        cv2.circle(img, (ex, ey), int(r * 0.07), (40, 30, 20), -1)
        cv2.line(
            img, (ex - int(r * 0.2), ey - int(r * 0.2)), (ex + int(r * 0.2), ey - int(r * 0.22)), hair, max(2, r // 25)
        )
    cv2.line(img, (cx, cy - int(r * 0.05)), (cx - int(r * 0.07), cy + int(r * 0.25)), (110, 140, 190), max(2, r // 30))
    cv2.ellipse(img, (cx, cy + int(r * 0.5)), (int(r * 0.25), int(r * 0.09)), 0, 0, 180, (60, 60, 160), -1)


def encode(path, scene, seconds):
    """`scene(t)` -> lista de (cx_frac, cy_frac, radio) de las caras de ese instante."""
    frames = []
    for i in range(int(seconds * FPS)):
        img = np.full((H, W, 3), (90, 110, 90), np.uint8)
        for cx, cy, r in scene(i / FPS):
            draw_face(img, round(cx * W), round(cy * H), r)
        frames.append(img[..., ::-1].tobytes())
    cmd = [
        str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
        "-i", "-", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", str(path),
    ]  # fmt: skip
    subprocess.run(cmd, input=b"".join(frames), check=True)
    return path


def x_of(t):
    return 0.5 + 0.22 * np.sin(2 * np.pi * t / 6)  # 0,28 … 0,72


def scene_moving(t):
    return [(x_of(t), 0.45, 75)]


def scene_two(t):
    return [(0.3, 0.45, 95), (0.72, 0.5, 55)]


def scene_cut(t):
    """0–2 s cara a la izquierda; 2–4 s ninguna; 4–6 s cara a la derecha (otro plano)."""
    if t < 2:
        return [(0.28, 0.45, 75)]
    if t < 4:
        return []
    return [(0.72, 0.45, 75)]


@pytest.fixture(scope="module")
def videos(tmp_path_factory):
    d = tmp_path_factory.mktemp("p9bfaces")
    return {
        "moving": encode(d / "moving.mp4", scene_moving, 6),
        "two": encode(d / "two.mp4", scene_two, 3),
        "cut": encode(d / "cut.mp4", scene_cut, 6),
    }


def detect(path, seconds, model=MODEL):
    size = faces.analysis_size(W, H)
    frames = vision.read_frames(path, 0.0, seconds, Fraction(1), Fraction(faces.SAMPLE_FPS), size, fps_round="up")
    return faces.find_faces(frames, model, int(seconds * faces.SAMPLE_FPS))


# ---- Enlace de detecciones en personas (sin modelo) --------------------------------------------------------------------------


def F(cx, cy=0.5, w=0.1, score=0.9):
    return faces.Face(cx, cy, w, w * 1.3, score)


def test_link_follows_each_face_and_orders_the_protagonist_first():
    seq = [[F(0.2 + 0.01 * i, w=0.12), F(0.8, w=0.06)] for i in range(10)]
    people = faces.link(seq)
    assert len(people) == 2 and people[0].samples[0].w == 0.12  # la grande primero
    assert [round(s.cx, 2) for s in people[0].samples[:3]] == [0.2, 0.21, 0.22]
    assert all(s is not None and s.cx == 0.8 for s in people[1].samples)


def test_link_bridges_a_short_gap_but_not_a_long_one_and_drops_one_off_detections():
    short = [[F(0.5)] if i not in (4, 5) else [] for i in range(12)]
    assert len(faces.link(short)) == 1 and faces.link(short)[0].seen == 10
    looks_away = [[F(0.5)] if not 4 <= i <= 14 else [] for i in range(20)]
    assert len(faces.link(looks_away)) == 1  # 2,2 s sin verla en el mismo sitio: sigue siendo la misma persona
    long_gap = [[F(0.5)] if not 4 <= i <= 204 else [] for i in range(210)]
    assert len(faces.link(long_gap)) == 2  # tras 40 s sin verla, la de después es otra «persona»
    ghost = [[F(0.5)]] + [[] for _ in range(10)] + [[F(0.1)]]
    assert faces.link(ghost) == []  # vistas una sola vez: falsos positivos


# ---- Detección con YuNet --------------------------------------------------------------------------------------------------------


@needs_model
def test_yunet_locates_a_moving_face_against_the_known_position(videos):
    result = detect(videos["moving"], 6)
    assert len(result.people) == 1 and result.total >= 29
    p = result.people[0]
    assert p.seen / result.total > 0.9  # se ve casi siempre
    errors = [abs(s.cx - x_of(i / faces.SAMPLE_FPS)) for i, s in enumerate(p.samples) if s is not None]
    assert max(errors) < 0.012 and np.mean(errors) < 0.006, (max(errors), np.mean(errors))
    # Con el redondeo por defecto del filtro fps ('near') la muestra llega ~0,07 s tarde: la cámara iría por detrás.
    late = faces.find_faces(
        vision.read_frames(
            videos["moving"], 0.0, 6, Fraction(1), Fraction(faces.SAMPLE_FPS), faces.analysis_size(W, H)
        ),
        MODEL,
        30,
    )
    late_errors = [
        abs(s.cx - x_of(i / faces.SAMPLE_FPS)) for i, s in enumerate(late.people[0].samples) if s is not None
    ]
    assert np.mean(late_errors) > 2 * np.mean(errors)


@needs_model
def test_yunet_separates_two_faces_and_puts_the_largest_first(videos):
    result = detect(videos["two"], 3)
    assert len(result.people) == 2
    big, small = result.people
    assert abs(big.samples[2].cx - 0.3) < 0.03 and abs(small.samples[2].cx - 0.72) < 0.03
    assert big.weight > small.weight


@needs_model
def test_a_video_without_faces_reports_it(tmp_path):
    path = encode(tmp_path / "empty.mp4", lambda t: [], 2)
    result = detect(path, 2)
    assert result.people == [] and any("ninguna cara" in n for n in result.notes)


def test_a_missing_or_broken_model_is_refused(tmp_path):
    with pytest.raises(Exception):  # noqa: B017, PT011 - OpenCV lanza su propio error
        faces.make_detector(tmp_path / "no-existe.onnx", (640, 360))
    broken = tmp_path / "roto.onnx"
    broken.write_bytes(b"no es un modelo")
    with pytest.raises(Exception):  # noqa: B017, PT011
        faces.make_detector(broken, (640, 360))


# ---- Cámara virtual: de las caras al zoom con foco ---------------------------------------------------------------------------------


def faces_doc(media_path, canvas=(360, 640), clip_start=SEC, seconds=6):
    doc, ids = make_doc({"v.mp4": media_path}, ["v.mp4"])
    doc, info = edit(doc, op="clip.add", media_id=ids["v.mp4"], start=clip_start, duration=seconds * SEC)
    if canvas != (1280, 720):  # el primer clip fija el lienzo al tamaño del video; luego se cambia
        doc, _ = edit(doc, op="settings.update", width=canvas[0], height=canvas[1])
    return doc, info["clip_id"]


def fake_faces(clip_id, xs, y=0.45, t0=SEC, fps=5):
    return {
        "clip_id": clip_id, "t0": t0, "fps": {"num": fps, "den": 1},
        "people": [{"index": 0, "samples": [None if x is None else [x, y, 0.1, 0.13] for x in xs]}],
    }  # fmt: skip


@pytest.fixture(scope="module")
def plain_video(videos):
    return videos["moving"]


def test_fill_zoom_covers_a_vertical_canvas_with_a_horizontal_video(plain_video):
    doc, clip_id = faces_doc(plain_video, canvas=(360, 640))
    clip = next(c for t in doc["timeline"]["tracks"] for c in t["clips"])
    assert reframe.fill_zoom(doc, clip) == pytest.approx((16 / 9) / (9 / 16) * reframe.OVERSCAN, rel=1e-3)
    wide, _ = faces_doc(plain_video, canvas=(1280, 720))
    wclip = next(c for t in wide["timeline"]["tracks"] for c in t["clips"])
    assert reframe.fill_zoom(wide, wclip) == pytest.approx(reframe.OVERSCAN)  # ya lo llena: casi nada que ampliar


def test_reframe_focus_follows_the_face_across_the_image_and_uses_the_fill_zoom(plain_video):
    doc, clip_id = faces_doc(plain_video)
    xs = [0.3 + 0.4 * i / 29 for i in range(30)]  # de 0,3 a 0,7 durante 6 s
    edits = reframe.reframe_edits(doc, fake_faces(clip_id, xs), smooth_s=0.0)
    assert edits[0]["params"]["zoom"] == pytest.approx(3.1605 * reframe.OVERSCAN, rel=1e-3)
    fx = {e["param"]: e["points"] for e in edits[1:]}["focus_x"]
    assert (
        fx[0]["t"] == 0 and fx[0]["v"] == pytest.approx(0.3, abs=0.01) and fx[-1]["v"] == pytest.approx(0.7, abs=0.01)
    )
    assert len(fx) < 8  # una recta se simplifica
    fy = {e["param"]: e["points"] for e in edits[1:]}["focus_y"]
    assert all(abs(p["v"] - 0.5) < 0.03 for p in fy)  # el video llena el alto: la ventana no sube ni baja


def test_reframe_in_a_canvas_with_the_same_shape_zooms_in_and_follows(plain_video):
    doc, clip_id = faces_doc(plain_video, canvas=(1280, 720))
    edits = reframe.reframe_edits(doc, fake_faces(clip_id, [0.4] * 30, y=0.4), zoom=None)
    assert edits[0]["params"]["zoom"] == reframe.PUNCH_ZOOM
    fy = {e["param"]: e["points"] for e in edits[1:]}["focus_y"]
    assert fy[0]["v"] == pytest.approx(0.4, abs=0.01)


def test_a_cut_is_a_jump_not_a_pan_and_a_gap_holds_the_last_position(plain_video):
    doc, clip_id = faces_doc(plain_video)
    xs = [0.28] * 10 + [None] * 10 + [0.72] * 10  # 2 s, 2 s sin cara, 2 s
    edits = reframe.reframe_edits(doc, fake_faces(clip_id, xs), smooth_s=0.4)
    fx = {e["param"]: e["points"] for e in edits[1:]}["focus_x"]
    holds = [p for p in fx if p["ease"] == "hold"]
    assert len(holds) == 1 and holds[0]["v"] == pytest.approx(0.28, abs=0.01)
    after = next(p for p in fx if p["t"] > holds[0]["t"])
    assert (
        after["v"] == pytest.approx(0.72, abs=0.01) and after["t"] - holds[0]["t"] <= SEC // 4
    )  # salta en un instante
    mid = [p for p in fx if holds[0]["t"] > p["t"] > 0]
    assert all(abs(p["v"] - 0.28) < 0.01 for p in mid)  # durante el hueco la cámara no se mueve


def test_smoothing_removes_jitter_from_the_detections(plain_video):
    doc, clip_id = faces_doc(plain_video)
    rng = np.random.default_rng(3)
    xs = [0.5 + float(rng.normal(0, 0.01)) for _ in range(30)]
    raw = reframe.reframe_edits(doc, fake_faces(clip_id, xs), smooth_s=0.0)
    soft = reframe.reframe_edits(doc, fake_faces(clip_id, xs), smooth_s=1.2)
    raw_x = {e["param"]: e["points"] for e in raw[1:]}["focus_x"]
    soft_x = {e["param"]: e["points"] for e in soft[1:]}["focus_x"]
    interior = lambda pts: [p["v"] for p in pts[1:-1]]  # noqa: E731 - los extremos conservan su valor
    assert len(soft_x) < len(raw_x) and max(abs(v - 0.5) for v in interior(soft_x)) < 0.012
    assert max(abs(v - 0.5) for v in interior(raw_x)) > 0.015


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"person": 3}, "reframe.bad_person"),
        ({"zoom": 1.0}, "reframe.bad_zoom"),
        ({"smooth_s": 99}, "reframe.bad_smooth"),
    ],
)
def test_reframe_refuses_bad_requests(plain_video, kwargs, code):
    doc, clip_id = faces_doc(plain_video)
    with pytest.raises(VeditError) as exc:
        reframe.reframe_edits(doc, fake_faces(clip_id, [0.5] * 30), **kwargs)
    assert exc.value.code == code


def test_a_clip_that_already_has_zoom_is_not_reframed_over_it(plain_video):
    doc, clip_id = faces_doc(plain_video)
    zoomed, _ = edit(doc, op="clip.update", clip_id=clip_id, params={"zoom": 2})
    with pytest.raises(VeditError) as exc:
        reframe.reframe_edits(zoomed, fake_faces(clip_id, [0.5] * 30))
    assert exc.value.code == "reframe.not_plain"
    with pytest.raises(VeditError) as exc:
        reframe.reframe_edits(doc, fake_faces(clip_id, [None] * 30))
    assert exc.value.code == "reframe.no_face"


# ---- Por la API, con YuNet real, y exportado -----------------------------------------------------------------------------------------


def call(client, method, path, **kw):
    r = client.request(method, path, headers=H_, **kw)
    assert r.status_code == 200, f"{method} {path}: {r.text}"
    return r.json()


def wait(client, job_id, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in call(client, "GET", "/api/jobs?all=true")["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.2)
    raise TimeoutError


@pytest.fixture
def client(tmp_path):
    models = ROOT / "models" if MODEL.is_file() else tmp_path / "models"
    with TestClient(
        create_app(Settings(token="t", data_dir=tmp_path, models_dir=models), registry=CapabilityRegistry())
    ) as c:
        yield c


def face_center_x(path, t):
    """Centro horizontal (fracción) de los píxeles de piel del fotograma en el instante t."""
    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-ss", f"{t}", "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        capture_output=True, check=True,
    )  # fmt: skip
    info = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffprobe), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
        capture_output=True, check=True, text=True,
    ).stdout.strip().split(",")  # fmt: skip
    w, h = int(info[0]), int(info[1])
    img = np.frombuffer(out.stdout, dtype=np.uint8).reshape(h, w, 3).astype(int)
    mask = (abs(img[..., 0] - SKIN[0]) < 25) & (abs(img[..., 1] - SKIN[1]) < 25) & (abs(img[..., 2] - SKIN[2]) < 25)
    ys, xs = np.nonzero(mask)
    assert len(xs) > 200, "no se ve la cara en el fotograma"
    return xs.mean() / w


def black_rows(path, t):
    """Filas negras seguidas en el borde superior o inferior del fotograma (la mayor de las dos)."""
    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-ss", f"{t}", "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True,
    )  # fmt: skip
    info = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffprobe), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
        capture_output=True, check=True, text=True,
    ).stdout.strip().split(",")  # fmt: skip
    w, h = int(info[0]), int(info[1])
    rows = np.frombuffer(out.stdout, dtype=np.uint8).reshape(h, w).mean(axis=1)
    dark = rows < 20
    top = int(np.argmin(dark)) if not dark.all() else h
    bottom = int(np.argmin(dark[::-1])) if not dark.all() else h
    return max(top, bottom)


def test_a_face_near_the_top_does_not_pull_the_window_out_of_the_image(plain_video):
    """Con el zoom de relleno la ventana ocupa todo el alto de la imagen: aunque la cara esté arriba, el foco no se sale."""
    doc, clip_id = faces_doc(plain_video)
    edits = reframe.reframe_edits(doc, fake_faces(clip_id, [0.5] * 30, y=0.1), smooth_s=0.0)
    fy = {e["param"]: e["points"] for e in edits[1:]}["focus_y"]
    assert all(
        abs(p["v"] - 0.5) < 0.01 for p in fy
    )  # la cara está en y=0,1 pero el foco se queda en el centro de la imagen


def test_the_api_asks_for_the_model_when_it_is_missing(tmp_path, videos):
    with TestClient(
        create_app(Settings(token="t", data_dir=tmp_path, models_dir=tmp_path / "vacio"), registry=CapabilityRegistry())
    ) as c:
        call(c, "POST", "/api/projects", json={"name": "Sin modelo"})
        imp = call(c, "POST", "/api/project/media/import", json={"paths": [str(videos["moving"])]})
        clip = call(
            c, "POST", "/api/project/edit", json={"op": "clip.add", "media_id": imp["imported"][0]["id"], "start": 0}
        )["info"]["clip_id"]
        r = c.post("/api/vision/faces", json={"clip_id": clip}, headers=H_)
        assert r.status_code == 409 or r.status_code == 400
        assert r.json()["code"] == "models.not_installed" and "YuNet" in r.json()["user_message"]


@needs_model
def test_faces_through_the_api_reframe_as_one_undoable_step_and_the_export_keeps_the_face_centred(
    client, videos, tmp_path
):
    call(client, "POST", "/api/projects", json={"name": "Reencuadre"})
    imp = call(client, "POST", "/api/project/media/import", json={"paths": [str(videos["moving"])]})
    media = imp["imported"][0]["id"]
    clip = call(client, "POST", "/api/project/edit", json={"op": "clip.add", "media_id": media, "start": 0})["info"][
        "clip_id"
    ]
    call(
        client, "POST", "/api/project/edit", json={"op": "settings.update", "width": 360, "height": 640}
    )  # proyecto vertical

    job = call(client, "POST", "/api/vision/faces", json={"clip_id": clip})
    done = wait(client, job["id"])
    assert done["status"] == "done", done
    fid = done["result"]["faces_id"]
    assert done["result"]["people"] == 1
    summary = call(client, "GET", f"/api/vision/faces/{fid}")
    assert summary["people"][0]["presence"] > 0.9 and "samples" not in summary["people"][0]
    assert call(client, "GET", "/api/vision/faces")["faces"][0]["id"] == fid

    before = call(client, "GET", "/api/project/history")["history"]
    applied = call(client, "POST", f"/api/vision/faces/{fid}/reframe", json={"person": 0, "smooth_s": 0.8})
    assert set(applied["keyframes"]) == {"focus_x", "focus_y"}
    after = call(client, "GET", "/api/project/history")["history"]
    assert len(after) == len(before) + 1 and after[0]["type"] == "batch"  # UNA operación

    doc = call(client, "GET", "/api/project")["document"]
    out = run_export(
        build_plan(doc, ExportSettings(360, 640, None, "libx264", "low", "contain")),
        tmp_path / "x",
        tmp_path / "t",
        "reframe",
    )["path"]
    errors = []
    for t in (0.5, 1.5, 2.5, 3.5, 4.5, 5.4):
        errors.append(abs(face_center_x(out, t) - 0.5))
    assert max(errors) < 0.06, errors  # la cara queda en el centro del cuadro vertical durante todo el clip
    for t in (0.5, 3.0):  # y la imagen llena el cuadro: sin franjas negras arriba ni abajo
        assert black_rows(out, t) <= 1, (t, black_rows(out, t))

    # Sin reencuadre (ajuste «contain» sin zoom) la cara no llena el cuadro vertical: la imagen es una franja.
    call(client, "POST", "/api/project/undo")
    clip_after = next(
        c for t in call(client, "GET", "/api/project")["document"]["timeline"]["tracks"] for c in t["clips"]
    )
    assert "automation" not in clip_after and (clip_after.get("params") or {}).get("zoom", 1) == 1
    assert call(client, "DELETE", f"/api/vision/faces/{fid}")["faces"] == []
