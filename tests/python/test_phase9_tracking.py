"""Fase 9 · seguimiento de movimiento: el seguidor (OpenCV), la conversión a keyframes y todo el recorrido por la API."""

import subprocess
import time
from fractions import Fraction

import numpy as np
import pytest
from fastapi.testclient import TestClient
from p6_helpers import solid_video
from timeline_helpers import SEC, edit, make_doc

from vedit_ai import vision
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine import tracking
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export

W, H, FPS, N = 320, 240, 30, 60
PATCH = 48
H_ = {TOKEN_HEADER: "t"}


def object_center(i: int) -> tuple[float, float]:
    """Centro (píxeles) del objeto en el fotograma i: se mueve en diagonal con una pequeña curva."""
    return 84 + 3.0 * i, 74 + 2.0 * i + 10 * np.sin(i / 12)


def render_frames() -> list[np.ndarray]:
    rng = np.random.default_rng(7)
    background = rng.integers(30, 120, (H, W), dtype=np.uint8)
    background = np.kron(background[::4, ::4], np.ones((4, 4), dtype=np.uint8))  # textura de bloques
    texture = rng.integers(0, 255, (PATCH, PATCH), dtype=np.uint8)
    texture[:4, :] = 255
    texture[:, :4] = 255
    frames = []
    for i in range(N):
        f = background.copy()
        cx, cy = object_center(i)
        x0, y0 = int(round(cx - PATCH / 2)), int(round(cy - PATCH / 2))
        f[y0 : y0 + PATCH, x0 : x0 + PATCH] = texture
        frames.append(np.stack([f, f, f], axis=-1))
    return frames


@pytest.fixture(scope="module")
def moving_video(tmp_path_factory):
    path = tmp_path_factory.mktemp("p9track") / "moving.mp4"
    cmd = [
        str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
        "-i", "-", "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", str(path),
    ]  # fmt: skip
    subprocess.run(cmd, input=b"".join(f.tobytes() for f in render_frames()), check=True)
    return path


def first_box() -> dict:
    cx, cy = object_center(0)
    return {"x": (cx - PATCH / 2) / W, "y": (cy - PATCH / 2) / H, "w": PATCH / W, "h": PATCH / H}


# ---- El seguidor -----------------------------------------------------------------------------------------------------------------


def test_the_tracker_follows_the_object_within_a_few_pixels(moving_video):
    box = first_box()
    frames = vision.read_frames(moving_video, 0.0, N / FPS, Fraction(1), Fraction(FPS), (W, H))
    result = vision.track(frames, (box["x"], box["y"], box["w"], box["h"]), N)
    assert len(result.samples) == N and result.lost_at is None
    errors = [
        np.hypot(s.cx * W - object_center(i)[0], s.cy * H - object_center(i)[1]) for i, s in enumerate(result.samples)
    ]
    assert max(errors) < 5.0 and np.mean(errors) < 2.0, (max(errors), np.mean(errors))
    assert all(s.ok for s in result.samples)


def test_a_faster_clip_samples_the_motion_at_the_project_rate(moving_video):
    """A velocidad 2× el objeto recorre el doble por fotograma del proyecto (y hay la mitad de fotogramas)."""
    box = first_box()
    frames = vision.read_frames(moving_video, 0.0, N / FPS, Fraction(2), Fraction(FPS), (W, H))
    result = vision.track(frames, (box["x"], box["y"], box["w"], box["h"]), N // 2)
    assert abs(len(result.samples) - N // 2) <= 1
    for i in (5, 15, 25):
        want = object_center(2 * i)
        assert abs(result.samples[i].cx * W - want[0]) < 6 and abs(result.samples[i].cy * H - want[1]) < 6


def test_bad_boxes_and_algorithms_are_refused_and_a_lost_object_stops_the_track(moving_video):
    with pytest.raises(VeditError):
        vision.track(iter([]), (0.9, 0.9, 0.3, 0.3), 10)
    with pytest.raises(VeditError):
        vision.track(iter([]), (0.1, 0.1, 0.001, 0.2), 10)
    with pytest.raises(VeditError):
        vision.track(iter([]), (0.1, 0.1, 0.2, 0.2), 10, algorithm="magia")
    with pytest.raises(VeditError):
        vision.track(iter([]), (0.1, 0.1, 0.2, 0.2), 10)  # sin fotogramas
    box = first_box()
    frames = render_frames()
    black = np.zeros_like(frames[0])
    stream = iter(frames[:15] + [black] * 40)  # el objeto desaparece en el fotograma 15
    result = vision.track(stream, (box["x"], box["y"], box["w"], box["h"]), 55)
    assert result.lost_at is not None and 14 <= result.lost_at <= 30 and len(result.samples) == result.lost_at
    assert any("perdió" in n for n in result.notes)


# ---- De la trayectoria a los keyframes -----------------------------------------------------------------------------------------


def test_smoothing_and_simplifying():
    noisy = [0.5 + (0.01 if i % 2 else -0.01) for i in range(21)]
    assert max(abs(v - 0.5) for v in tracking.smooth(noisy, 5)[2:-2]) < 0.005
    assert tracking.smooth([1.0, 2.0], 5) == [1.0, 2.0]
    line = [(i * 100, 0.1 * i) for i in range(50)]
    assert tracking.simplify(line, 0.001) == [line[0], line[-1]]  # una recta se queda en dos puntos
    bent = line[:25] + [(2400 + i * 100, 2.4 - 0.1 * i) for i in range(1, 26)]
    assert len(tracking.simplify(bent, 0.001)) == 3  # con un codo, tres


@pytest.fixture
def doc_and_track(moving_video):
    media_files = {"moving.mp4": moving_video}
    doc, ids = make_doc(media_files, ["moving.mp4"])
    doc["settings"].update(width=W, height=H)
    doc, info = edit(
        doc, op="clip.add", media_id=ids["moving.mp4"], start=SEC, duration=N * SEC // FPS
    )  # el clip empieza a 1 s
    cx = [object_center(i)[0] / W for i in range(N)]
    cy = [object_center(i)[1] / H for i in range(N)]
    track = {
        "id": "abc", "clip_id": info["clip_id"], "media_id": ids["moving.mp4"], "t0": SEC, "fps": {"num": FPS, "den": 1},
        "samples": [[cx[i], cy[i], PATCH / W, PATCH / H, True] for i in range(N)],
    }  # fmt: skip
    return doc, track, info["clip_id"]


def test_graphic_keyframes_move_with_the_object_in_canvas_fractions(doc_and_track):
    doc, track, clip_id = doc_and_track
    doc, over = edit(doc, op="track.add", kind="video")
    doc, c2 = edit(
        doc,
        op="clip.add",
        media_id=doc["media"][0]["id"],
        start=SEC,
        duration=N * SEC // FPS,
        track_id=over["track_id"],
    )
    edits = tracking.follow_edits(doc, track, "graphic", c2["clip_id"], smooth_frames=1)
    assert [e["param"] for e in edits] == ["x", "y"] and all(e["clip_id"] == c2["clip_id"] for e in edits)
    xs = edits[0]["points"]
    assert xs[0]["t"] == 0 and xs[0]["v"] == pytest.approx(
        0.0, abs=1e-6
    )  # parte de donde el usuario puso el gráfico (0)
    assert xs[-1]["v"] == pytest.approx((object_center(N - 1)[0] - object_center(0)[0]) / W, abs=0.003)
    assert len(xs) < 20  # simplificado: no un keyframe por fotograma


def test_a_different_canvas_aspect_scales_the_motion_by_the_visible_fraction(doc_and_track):
    doc, track, clip_id = doc_and_track
    doc["settings"].update(width=640, height=360)  # 16:9: el video 4:3 ocupa 0,75 del ancho del lienzo
    doc, over = edit(doc, op="track.add", kind="video")
    doc, c2 = edit(
        doc,
        op="clip.add",
        media_id=doc["media"][0]["id"],
        start=SEC,
        duration=N * SEC // FPS,
        track_id=over["track_id"],
    )
    edits = tracking.follow_edits(doc, track, "graphic", c2["clip_id"], smooth_frames=1)
    dx = (object_center(N - 1)[0] - object_center(0)[0]) / W
    assert edits[0]["points"][-1]["v"] == pytest.approx(dx * 0.75, abs=0.004)
    dy = (object_center(N - 1)[1] - object_center(0)[1]) / H
    assert edits[1]["points"][-1]["v"] == pytest.approx(dy * 1.0, abs=0.004)


def test_zoom_mode_centres_the_window_on_the_object(doc_and_track):
    doc, track, clip_id = doc_and_track
    edits = tracking.follow_edits(doc, track, "zoom", smooth_frames=1, zoom=2.0)
    assert edits[0] == {"op": "clip.update", "clip_id": clip_id, "params": {"zoom": 2.0}}
    fx = edits[1]["points"]
    assert fx[0]["v"] == pytest.approx(object_center(0)[0] / W, abs=0.003) and edits[1]["param"] == "focus_x"
    assert all(0 <= p["v"] <= 1 for p in fx + edits[2]["points"])


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"mode": "raro"}, "tracking.bad_mode"),
        ({"mode": "graphic", "target_id": "nada"}, "tracking.unknown_clip"),
        ({"mode": "graphic", "target_id": None}, "tracking.unknown_clip"),
        ({"mode": "graphic", "target_id": "SELF"}, "tracking.same_clip"),
        ({"mode": "zoom", "zoom": 1.0}, "tracking.bad_zoom"),
        ({"mode": "zoom", "smooth_frames": 99}, "tracking.bad_smooth"),
    ],
)
def test_follow_edits_refuse_bad_requests(doc_and_track, kwargs, code):
    doc, track, clip_id = doc_and_track
    if kwargs.get("target_id") == "SELF":
        kwargs = {**kwargs, "target_id": clip_id}
    with pytest.raises(VeditError) as exc:
        tracking.follow_edits(doc, track, **kwargs)
    assert exc.value.code == code


def test_a_tracked_clip_with_zoom_cannot_receive_a_graphic_but_can_still_be_followed_with_zoom(doc_and_track):
    doc, track, clip_id = doc_and_track
    doc, over = edit(doc, op="track.add", kind="video")
    doc, c2 = edit(
        doc, op="clip.add", media_id=doc["media"][0]["id"], start=SEC, duration=SEC, track_id=over["track_id"]
    )
    zoomed, _ = edit(doc, op="clip.update", clip_id=clip_id, params={"zoom": 2})
    with pytest.raises(VeditError) as exc:
        tracking.follow_edits(zoomed, track, "graphic", c2["clip_id"])
    assert exc.value.code == "tracking.not_plain"
    assert tracking.follow_edits(zoomed, track, "zoom", zoom=3.0)


# ---- Por la API y exportado -------------------------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(token="t", data_dir=tmp_path), registry=CapabilityRegistry())) as c:
        yield c


def call(client, method, path, **kw):
    r = client.request(method, path, headers=H_, **kw)
    assert r.status_code == 200, f"{method} {path}: {r.text}"
    return r.json()


def wait(client, job_id, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in call(client, "GET", "/api/jobs")["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.2)
    raise TimeoutError


def blue_center(path, t, w=W, h=H):
    raw = ffmpeg.run  # noqa: F841 (se usa subprocess abajo)
    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-ss", f"{t}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={w}:{h},format=rgb24", "-f", "rawvideo", "-"],
        capture_output=True, check=True,
    )  # fmt: skip
    img = np.frombuffer(out.stdout, dtype=np.uint8).reshape(h, w, 3).astype(int)
    mask = (img[..., 2] > 150) & (img[..., 0] < 90) & (img[..., 1] < 90)
    ys, xs = np.nonzero(mask)
    assert len(xs) > 50, "no se ve el gráfico azul"
    return xs.mean() / w, ys.mean() / h


def test_track_through_the_api_apply_as_one_undoable_step_and_see_it_in_the_export(client, moving_video, tmp_path):
    blue = solid_video(tmp_path / "blue.mp4", "blue", w=64, h=64, dur=3)
    call(client, "POST", "/api/projects", json={"name": "Seguimiento"})
    imp = call(client, "POST", "/api/project/media/import", json={"paths": [str(moving_video), str(blue)]})
    video, overlay = (m["id"] for m in imp["imported"])

    def op(**body):
        return call(client, "POST", "/api/project/edit", json=body)["info"]

    op(op="clip.add", media_id=video, start=0, duration=N * SEC // FPS)
    base_clip = call(client, "GET", "/api/project")["document"]["timeline"]["tracks"][0]["clips"][0]["id"]
    track_id = op(op="track.add", kind="video")["track_id"]
    over = op(op="clip.add", media_id=overlay, start=0, duration=N * SEC // FPS, track_id=track_id)["clip_id"]
    cx0, cy0 = object_center(0)
    op(
        op="clip.update", clip_id=over, params={"scale": 0.2, "x": cx0 / W - 0.5, "y": cy0 / H - 0.5}
    )  # sobre el objeto, en el fotograma 0

    job = call(client, "POST", "/api/vision/track", json={"clip_id": base_clip, "box": first_box(), "time": 0})
    done = wait(client, job["id"])
    assert done["status"] == "done", done
    tid = done["result"]["track_id"]
    assert done["result"]["frames"] == N and done["result"]["lost_at"] is None
    summary = call(client, "GET", f"/api/vision/tracks/{tid}")
    assert (
        summary["frames"] == N
        and "samples" not in summary
        and call(client, "GET", "/api/vision/tracks")["tracks"][0]["id"] == tid
    )

    before = call(client, "GET", "/api/project/history")["history"]
    applied = call(
        client, "POST", f"/api/vision/tracks/{tid}/apply", json={"mode": "graphic", "target_id": over, "smooth": 3}
    )
    assert set(applied["keyframes"]) == {"x", "y"}
    after = call(client, "GET", "/api/project/history")["history"]
    assert len(after) == len(before) + 1 and after[0]["type"] == "batch"  # UNA operación
    clip = next(
        c
        for t in call(client, "GET", "/api/project")["document"]["timeline"]["tracks"]
        for c in t["clips"]
        if c["id"] == over
    )
    assert set(clip["automation"]) == {"x", "y"}

    doc = call(client, "GET", "/api/project")["document"]
    st = ExportSettings(W, H, None, "libx264", "low", "contain")
    out = run_export(build_plan(doc, st), tmp_path / "x", tmp_path / "t", "follow")["path"]
    for i in (5, 20, 35, 50):  # el gráfico azul está donde está el objeto en esos instantes
        got = blue_center(out, i / FPS)
        want = (object_center(i)[0] / W, object_center(i)[1] / H)
        assert abs(got[0] - want[0]) < 0.03 and abs(got[1] - want[1]) < 0.03, (i, got, want)

    call(client, "POST", "/api/project/undo")
    clip = next(
        c
        for t in call(client, "GET", "/api/project")["document"]["timeline"]["tracks"]
        for c in t["clips"]
        if c["id"] == over
    )
    assert "automation" not in clip  # deshacer quita ambos keyframes de una vez
    assert call(client, "DELETE", f"/api/vision/tracks/{tid}")["tracks"] == []


def test_the_api_refuses_a_still_image_a_frozen_frame_and_a_time_outside_the_clip(client, moving_video, media_files):
    call(client, "POST", "/api/projects", json={"name": "Errores"})
    imp = call(
        client, "POST", "/api/project/media/import", json={"paths": [str(moving_video), str(media_files["frame.png"])]}
    )
    video, image = (m["id"] for m in imp["imported"])
    clip = call(
        client, "POST", "/api/project/edit", json={"op": "clip.add", "media_id": video, "start": 0, "duration": SEC}
    )["info"]["clip_id"]
    pic = call(client, "POST", "/api/project/edit", json={"op": "clip.add", "media_id": image, "start": 2 * SEC})[
        "info"
    ]["clip_id"]
    for body, code in (
        ({"clip_id": pic, "box": first_box(), "time": 2 * SEC}, "tracking.not_video"),
        ({"clip_id": clip, "box": first_box(), "time": 5 * SEC}, "tracking.bad_time"),
        ({"clip_id": "nada", "box": first_box(), "time": 0}, "tracking.unknown_clip"),
        ({"clip_id": clip, "box": {"x": 0.1}, "time": 0}, "tracking.bad_box"),
        ({"clip_id": clip, "box": first_box(), "time": 0, "algorithm": "x"}, "tracking.bad_algorithm"),
    ):
        r = client.post("/api/vision/track", json=body, headers=H_)
        assert r.status_code == 400 and r.json()["code"] == code, (body, r.text)
