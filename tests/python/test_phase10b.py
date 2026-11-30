"""Fase 10b · agrupar clips (formato v3), guardar el fotograma, capítulos, lotes, LUT, grano, parpadeo, desenfoque de
movimiento, color automático y corrección de subtítulos."""

import json
import random
import sqlite3
import subprocess
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_phase10_edit import SEC, Ed, _two_clips
from timeline_helpers import edit, make_doc

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.projects import migrations
from vedit_backend.projects.store import Project
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine.color import bake, grade, load_cube
from vedit_engine.color.analysis import auto_color
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.render.chapters import chapter_bar_scene, chapters_from_markers, ffmetadata
from vedit_engine.render.segments import run_segmented_export, segment_cache, should_segment
from vedit_engine.render.snapshot import save_frame, window_document


def _png(path) -> np.ndarray:
    raw = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, dtype=np.uint8).astype(np.int16)


# ---- Agrupar clips ----------------------------------------------------------------------------------------------------


def test_grouped_clips_move_copy_and_delete_together_but_trim_alone():
    ed = Ed()
    a, b = _two_clips(ed)  # v1 [0, 4) y v2 [4, 8) en la pista de vídeo
    m = ed.do(op="clip.add", media_id="a1", start=10 * SEC, duration=2 * SEC).info["clip_id"]
    group = ed.do(op="clip.group", clip_ids=[b, m]).info["group"]
    assert ed.clip(b)["group"] == ed.clip(m)["group"] == group and "group" not in ed.clip(a)
    ed.do(op="clip.move", clip_id=b, start=5 * SEC)  # se mueve el grupo entero la misma distancia
    assert ed.clip(b)["timeline_start"] == 5 * SEC and ed.clip(m)["timeline_start"] == 11 * SEC
    ed.do(op="clip.move", items=[{"clip_id": b, "start": 4 * SEC}], ignore_link=True)  # Alt: solo ese
    assert ed.clip(m)["timeline_start"] == 11 * SEC
    ed.do(op="clip.trim", clip_id=m, edge="end", time=12 * SEC)  # recortar no arrastra al grupo
    assert ed.clip(b)["duration"] == 4 * SEC
    pasted = ed.do(op="clip.paste", time=20 * SEC, items=[{"clip": ed.clip(b)}, {"clip": ed.clip(m)}]).info["clip_ids"]
    new_groups = {ed.clip(c)["group"] for c in pasted}
    assert len(new_groups) == 1 and group not in new_groups  # la copia es un grupo propio
    ed.do(op="clip.delete", clip_ids=[m])
    ids = {c["id"] for t in ed.doc["timeline"]["tracks"] for c in t["clips"]}
    assert b not in ids and m not in ids and a in ids


def test_groups_merge_follow_links_and_vanish_when_alone():
    ed = Ed()
    a, b = _two_clips(ed)
    audio = ed.do(op="clip.detach_audio", clip_ids=[a]).info["clip_ids"][0]  # vinculado a «a»
    ed.do(op="clip.group", clip_ids=[a, b])
    ed.do(op="clip.move", clip_id=b, start=10 * SEC)  # mueve b, su grupo (a) y lo vinculado a a
    assert ed.clip(a)["timeline_start"] == 6 * SEC and ed.clip(audio)["timeline_start"] == 6 * SEC
    c = ed.do(op="clip.add", media_id="v1", start=0, duration=2 * SEC).info["clip_id"]
    g = ed.do(op="clip.group", clip_ids=[c, a]).info["group"]  # funde el grupo anterior
    assert ed.clip(b)["group"] == ed.clip(c)["group"] == g
    ed.do(op="clip.ungroup", clip_ids=[b])
    assert not any("group" in ed.clip(x) for x in (a, b, c))
    ed.do(op="clip.group", clip_ids=[b, c])
    ed.do(op="clip.delete", clip_ids=[c], ignore_link=True)
    assert "group" not in ed.clip(b)  # un grupo de un solo clip deja de serlo
    with pytest.raises(VeditError):
        ed.do(op="clip.group", clip_ids=[b])
    with pytest.raises(VeditError):
        ed.do(op="clip.ungroup", clip_ids=[b])


def test_random_edits_with_groups_undo_to_the_start():
    rng = random.Random(10)
    for _ in range(20):
        ed = Ed()
        start = json.dumps(ed.doc, sort_keys=True)
        ids = list(_two_clips(ed)) + [ed.do(op="clip.add", media_id="a1", start=0, duration=3 * SEC).info["clip_id"]]
        for _ in range(15):
            alive = [c["id"] for t in ed.doc["timeline"]["tracks"] for c in t["clips"]]
            if not alive:
                break
            pick = rng.sample(alive, min(len(alive), rng.choice([1, 2, 3])))
            op = rng.choice(["group", "ungroup", "move", "delete", "split"])
            try:
                if op == "group":
                    ed.do(op="clip.group", clip_ids=pick)
                elif op == "ungroup":
                    ed.do(op="clip.ungroup", clip_ids=pick)
                elif op == "move":
                    ed.do(op="clip.move", clip_id=pick[0], start=rng.randrange(0, 30) * SEC // 2)
                elif op == "delete":
                    ed.do(op="clip.delete", clip_ids=pick[:1])
                else:
                    clip = ed.clip(pick[0])
                    ed.do(op="clip.split", clip_ids=[pick[0]], time=clip["timeline_start"] + clip["duration"] // 2)
            except VeditError:
                continue
            groups: dict[str, int] = {}
            for t in ed.doc["timeline"]["tracks"]:
                for c in t["clips"]:
                    if c.get("group"):
                        groups[c["group"]] = groups.get(c["group"], 0) + 1
            assert all(n >= 2 for n in groups.values())
        while ed.history:
            ed.undo()
        assert json.dumps(ed.doc, sort_keys=True) == start
        assert ids


def test_a_v2_project_is_migrated_to_v3_with_a_copy(tmp_path):
    p = Project.create(tmp_path, "Dos")
    p.close()
    conn = sqlite3.connect(p.path)
    doc = json.loads(conn.execute("SELECT json FROM document").fetchone()[0])
    doc["schema_version"] = 2
    conn.execute("UPDATE document SET json=?", (json.dumps(doc),))
    conn.commit()
    conn.close()
    opened = Project.open(p.path, tmp_path / "backups")
    assert opened.document["schema_version"] == migrations.CURRENT_VERSION == 4
    opened.close()
    (copy_,) = (tmp_path / "backups" / p.path.stem / "migraciones").glob("*.vedit")
    assert "antes-de-migrar-v2" in copy_.name


# ---- Guardar el fotograma -------------------------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("at", [0.5, 3.2, 5.9, 9.4])
def test_the_saved_frame_is_the_exported_one(media_files, tmp_path, at):
    """La ventana (solo los clips que se ven, con el principio recortado) da los mismos píxeles que renderizar desde 0."""
    doc, ids = make_doc(media_files, ["clip_h264.mp4", "sync.mp4", "frame.png"])
    doc, i1 = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=8 * SEC)
    doc, _ = edit(doc, op="clip.update", clip_ids=[i1["clip_id"]], params={"fade_in": SEC, "rotation": 12, "opacity": 0.8})
    doc, _ = edit(doc, op="clip.automation.set", clip_id=i1["clip_id"], param="x",
                  points=[{"t": 0, "v": -0.2}, {"t": 8 * SEC, "v": 0.2}])  # fmt: skip
    doc, _ = edit(doc, op="track.add", kind="video")
    top = doc["timeline"]["tracks"][0]["id"]
    doc, _ = edit(doc, op="clip.add", media_id=ids["frame.png"], start=5 * SEC, duration=5 * SEC, track_id=top)
    doc, _ = edit(doc, op="clip.update", clip_ids=[doc["timeline"]["tracks"][0]["clips"][0]["id"]], params={"scale": 0.4})
    t = round(at * 30) * SEC // 30
    fast = save_frame(doc, t, tmp_path / "a", tmp_path / "t", "ventana")
    full = save_frame(doc, t, tmp_path / "b", tmp_path / "t", "completo", full=True)
    a, b = _png(fast), _png(full)
    assert a.shape == b.shape and np.abs(a - b).max() <= 2, np.abs(a - b).max()
    window, origin = window_document(doc, t)
    assert origin <= t and all(c["timeline_start"] >= 0 for tr in window["timeline"]["tracks"] for c in tr["clips"])


def _chapters_of(path) -> list[tuple[float, float, str]]:
    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffprobe), "-v", "error", "-show_chapters", "-of", "json", str(path)],
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout  # fmt: skip
    return [(float(c["start_time"]), float(c["end_time"]), c["tags"]["title"]) for c in json.loads(out)["chapters"]]


def test_chapters_come_from_markers():
    m = lambda t, name="": {"id": str(t), "time": int(t * SEC), "color": "red", "name": name}  # noqa: E731
    chapters = chapters_from_markers([m(5, "Parte = 1; #a"), m(5.4), m(12, "Final"), m(19.5)], 20 * SEC)
    assert [(c["start"] / SEC, c["end"] / SEC, c["title"]) for c in chapters] == [
        (0, 5, "Inicio"), (5, 12, "Parte = 1; #a"), (12, 20, "Final"),
    ]  # fmt: skip  (5,4 s y 19,5 s quedan a menos de 1 s del anterior o del final)
    assert chapters_from_markers([m(0, "Todo")], 10 * SEC) == [{"start": 0, "end": 10 * SEC, "title": "Todo"}]
    assert chapters_from_markers([], 10 * SEC) == []
    assert "title=Parte \\= 1\\; \\#a" in ffmetadata(chapters)


@pytest.mark.integration
@pytest.mark.parametrize("container", ["mp4", "mkv"])
def test_exported_files_carry_the_chapters(media_files, tmp_path, container):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=6 * SEC)
    doc, _ = edit(doc, op="marker.add", time=2 * SEC, name="Segunda")
    doc, _ = edit(doc, op="marker.add", time=4 * SEC, name="Tercera")
    st = ExportSettings.from_profile(
        {"id": "t", "width": 320, "height": 240, "encoder": "libx264", "quality": "low", "fit": "contain"},
        container=container, chapters=True,
    )  # fmt: skip
    report = run_export(build_plan(doc, st), tmp_path / "x", tmp_path / "t", "capitulos")
    assert report["ok"], report["problems"]
    got = _chapters_of(report["path"])
    assert [t for *_, t in got] == ["Inicio", "Segunda", "Tercera"]
    assert [s for s, *_ in got] == pytest.approx([0, 2, 4], abs=0.01) and got[-1][1] == pytest.approx(6, abs=0.05)


@pytest.mark.integration
def test_segmented_exports_carry_the_chapters_too(media_files, tmp_path):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    for k in range(5):  # cinco clips de 8 s (40 s): hay cortes seguros para partir en más de un trozo
        doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=8 * k * SEC, duration=8 * SEC)
    doc, _ = edit(doc, op="marker.add", time=10 * SEC, name="Mitad")
    st = ExportSettings.from_profile(
        {"id": "t", "width": 320, "height": 240, "encoder": "libx264", "quality": "low", "fit": "contain"},
        segments="on", chapters=True,
    )  # fmt: skip
    segs = should_segment(doc, st)
    assert segs and len(segs) >= 2
    report = run_segmented_export(doc, st, segs, tmp_path / "x", tmp_path / "t", "trozos", segment_cache(tmp_path / "c"))
    assert report["ok"] and [t for *_, t in _chapters_of(report["path"])] == ["Inicio", "Mitad"]


def test_chapters_need_markers_and_a_container_that_keeps_them(media_files):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    base = {"id": "t", "width": 320, "height": 240, "encoder": "libx264", "quality": "low", "fit": "contain"}
    with pytest.raises(VeditError) as exc:
        build_plan(doc, ExportSettings.from_profile(base, chapters=True))
    assert exc.value.code == "render.no_chapters"
    with pytest.raises(VeditError) as exc:
        ExportSettings.from_profile(base, chapters=True, container="webm")
    assert exc.value.code == "export.bad_chapters"


def test_the_chapter_bar_is_a_valid_scene(media_files):
    chapters = chapters_from_markers([{"id": "a", "time": 3 * SEC, "color": "red", "name": "Dos"}], 9 * SEC)
    scene = chapter_bar_scene(chapters, 9 * SEC)
    doc, _ = make_doc(media_files, [])
    doc, info = edit(doc, op="graphic.add", scene=scene, start=0, duration=9 * SEC, name="Barra de capítulos")
    clip = doc["timeline"]["tracks"][0]["clips"][0]
    titles = [n for n in clip["scene"]["nodes"] if n["type"] == "text"]
    assert [(n["text"], n["start"], n["end"]) for n in titles] == [("Inicio", 0, 3 * SEC), ("Dos", 3 * SEC, 9 * SEC)]
    bar = next(n for n in clip["scene"]["nodes"] if n["id"] == "avance")
    assert bar["keys"]["width_frac"][-1] == {"t": 9 * SEC, "v": pytest.approx(0.94)}


# ---- Grano, quitar parpadeo y desenfoque de movimiento -----------------------------------------------------------


def _gray_frames(path, w=64, h=48) -> np.ndarray:
    raw = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-i", str(path), "-an", "-vf", f"scale={w}:{h},format=gray",
         "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, h, w).astype(np.float64)


def _export_with(media_files, tmp_path, path_key, effects, seconds=2, name="fx"):
    files = {"src": media_files[path_key]} if isinstance(path_key, str) and path_key in media_files else {"src": path_key}
    doc, ids = make_doc(files, ["src"])
    doc, info = edit(doc, op="clip.add", media_id=ids["src"], start=0, duration=seconds * SEC)
    if effects:
        doc, _ = edit(doc, op="clip.update", clip_ids=[info["clip_id"]], params={"effects": effects})
    st = ExportSettings(320, 240, None, "libx264", "high", "contain")
    report = run_export(build_plan(doc, st), tmp_path / name, tmp_path / "t", name)
    assert report["ok"], report["problems"]
    return report["path"]


@pytest.mark.integration
def test_film_grain_adds_fine_noise_that_changes_every_frame(media_files, tmp_path):
    # A resolución completa: reducida, el grano se promedia y desaparece.
    plain = _gray_frames(_export_with(media_files, tmp_path, "frame.png", None, name="original"), 320, 240)
    grain = _gray_frames(_export_with(media_files, tmp_path, "frame.png",
                                      [{"plugin": "builtin.effect.film-grain", "params": {"amount": 20}}], name="efecto"),
                         320, 240)  # fmt: skip
    still = np.abs(np.diff(plain, axis=0)).mean()  # una imagen fija: los fotogramas apenas cambian
    moving = np.abs(np.diff(grain, axis=0)).mean()
    assert still < 0.5 and moving > 2.0, (still, moving)
    assert abs(grain.mean() - plain.mean()) < 2.0  # el brillo medio no cambia


@pytest.mark.integration
def test_deflicker_evens_out_a_flickering_light(tmp_path, media_files):
    flicker = tmp_path / "parpadeo.mp4"
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i",
                    # Sin salirse del rango legal (la exportación recorta lo que pasa del blanco 235).
                    "testsrc2=s=320x240:r=30:d=3", "-vf", "eq=contrast=0.6:brightness='-0.1+0.08*mod(n,2)':eval=frame",
                    "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", str(flicker)], check=True)  # fmt: skip
    before = _gray_frames(_export_with(media_files, tmp_path, flicker, None, seconds=3, name="original"))
    after = _gray_frames(_export_with(media_files, tmp_path, flicker,
                                      [{"plugin": "builtin.effect.deflicker", "params": {"size": 9}}], seconds=3, name="efecto"))  # fmt: skip
    jump = lambda f: np.abs(np.diff(f.mean(axis=(1, 2)))).mean()  # noqa: E731  (salto de brillo entre fotogramas)
    assert jump(after) < 0.2 * jump(before), (jump(before), jump(after))  # medido sin exportar: 31,2 → 3,5 (−89 %)


@pytest.mark.integration
def test_motion_blur_smears_what_moves_and_leaves_still_images_alone(tmp_path, media_files):
    moving = tmp_path / "cuadro.mp4"
    # Un cuadro blanco que avanza 4 px por fotograma (con `geq`: `drawbox` no reevalúa `t` en cada fotograma).
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=c=black:s=320x240:r=30:d=2,format=yuv420p", "-vf",
                    "geq=lum='if(between(X,20+T*120,60+T*120)*between(Y,90,150),235,16)':cb=128:cr=128",
                    "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", str(moving)], check=True)  # fmt: skip
    fx = [{"plugin": "builtin.effect.motion-blur", "params": {"frames": 4}}]
    sharp = _gray_frames(_export_with(media_files, tmp_path, moving, None, name="original"), 320, 240)
    blurred = _gray_frames(_export_with(media_files, tmp_path, moving, fx, name="efecto"), 320, 240)
    middle = lambda f: ((f[30:] > 40) & (f[30:] < 200)).sum(axis=(1, 2)).mean()  # noqa: E731  (píxeles a medio camino)
    assert middle(blurred) > 3 * max(middle(sharp), 50), (middle(sharp), middle(blurred))
    still_a = _gray_frames(_export_with(media_files, tmp_path, "frame.png", None, name="fija"))
    still_b = _gray_frames(_export_with(media_files, tmp_path, "frame.png", fx, name="fija-fx"))
    assert np.abs(still_a[10:] - still_b[10:]).max() < 6  # lo quieto no cambia


# ---- Color automático -----------------------------------------------------------------------------------------------


def _lavfi_rgb(src: str) -> np.ndarray:
    raw = subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-f", "lavfi", "-i", src, "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout  # fmt: skip
    return np.frombuffer(raw, np.uint8).reshape(240, 320, 3).astype(np.float64) / 255.0


@pytest.mark.integration
@pytest.mark.parametrize("src", ["testsrc2=s=320x240", "smptebars=s=320x240"])
@pytest.mark.parametrize("cast", [{"temperature": 35, "exposure": -0.8}, {"temperature": -25, "tint": 20, "exposure": -0.4}])
def test_auto_color_removes_a_cast_and_an_exposure_error(src, cast):
    """En imágenes con zonas grises o blancas, el resultado no depende del tinte ni de la exposición de partida."""
    original = _lavfi_rgb(src)
    shifted = grade(original, cast)

    def fixed(x):
        found = auto_color([x * 255], 1.0)
        return grade(x, {k: v for k, v in found.items() if k != "neutral"})

    before = np.abs(shifted - original).mean() * 255
    after = np.abs(fixed(shifted) - fixed(original)).mean() * 255
    assert before > 10 and after < 0.15 * before, (before, after)  # medido: de 10–25 niveles a 0–0,7


def test_auto_color_leaves_white_alone_without_neutral_areas_and_never_returns_nan():
    rng = np.random.default_rng(1)
    saturated = np.zeros((120, 160, 3))
    saturated[..., 0] = rng.uniform(0.6, 1.0, (120, 160))  # todo rojo intenso: nada casi gris
    found = auto_color([saturated * 255])
    assert found["temperature"] == found["tint"] == 0 and found["neutral"] == 0
    black = auto_color([np.zeros((48, 64, 3))])
    assert all(np.isfinite(v) for v in black.values())
    half = auto_color([_lavfi_rgb("testsrc2=s=320x240") * 255], 0.5)
    full = auto_color([_lavfi_rgb("testsrc2=s=320x240") * 255], 1.0)
    assert half["exposure"] == pytest.approx(full["exposure"] / 2, abs=0.01)


@pytest.mark.integration
def test_auto_color_through_the_api_is_one_undoable_step(client, tmp_path):
    tinted = tmp_path / "tinte.mp4"
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "smptebars=s=320x240:r=30:d=2",
                    "-vf", "format=rgb24,colorchannelmixer=rr=1.0:gg=0.92:bb=0.72", "-c:v", "libx264", "-crf", "16",
                    "-pix_fmt", "yuv420p", str(tinted)], check=True)  # fmt: skip
    client.post("/api/projects", json={"name": "Auto"}, headers=H)
    (m,) = client.post("/api/project/media/import", json={"paths": [str(tinted)]}, headers=H).json()["imported"]
    cid = client.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0, "duration": 2 * SEC},
                      headers=H).json()["info"]["clip_id"]  # fmt: skip
    client.post("/api/project/edit", json={"op": "clip.update", "clip_ids": [cid], "params": {"color": {"saturation": 15}}},
                headers=H)  # fmt: skip
    r = client.post("/api/color/auto", json={"clip_ids": [cid]}, headers=H)
    assert r.status_code == 200, r.text
    color = client.get("/api/project", headers=H).json()["document"]["timeline"]["tracks"][0]["clips"][0]["params"]["color"]
    assert color["saturation"] == 15 and color["temperature"] < -5  # quita el tinte cálido y conserva lo demás
    assert client.get("/api/project/history", headers=H).json()["history"][0]["label"] == "Color automático"
    client.post("/api/project/undo", headers=H)
    color = client.get("/api/project", headers=H).json()["document"]["timeline"]["tracks"][0]["clips"][0]["params"]["color"]
    assert color == {"saturation": 15}


# ---- Por la API: LUT, lotes, fotograma y barra de capítulos ---------------------------------------------------------

TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def _wait_jobs(client, ids, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        jobs = {j["id"]: j for j in client.get("/api/jobs", headers=H).json()["jobs"]}
        if all(jobs.get(i, {}).get("status") in ("done", "failed", "cancelled") for i in ids):
            return [jobs[i] for i in ids]
        time.sleep(0.25)
    raise TimeoutError(ids)


def _api_project(client, media_files, seconds=3):
    client.post("/api/projects", json={"name": "Diez be"}, headers=H)
    (m,) = client.post("/api/project/media/import", json={"paths": [str(media_files["sync.mp4"])]}, headers=H).json()["imported"]
    r = client.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0, "duration": seconds * SEC},
                    headers=H)  # fmt: skip
    return r.json()["info"]["clip_id"]


@pytest.mark.integration
def test_the_exported_lut_is_the_clip_color(client, media_files, tmp_path):
    clip_id = _api_project(client, media_files)
    color = {"exposure": 0.5, "temperature": 30, "saturation": 25, "contrast": 10}
    client.post("/api/project/edit", json={"op": "clip.update", "clip_ids": [clip_id], "params": {"color": color}}, headers=H)
    r = client.post("/api/color/export-lut", json={"clip_id": clip_id, "name": "Cálido: prueba"}, headers=H)
    assert r.status_code == 200, r.text
    path = r.json()["path"]
    assert path.endswith(".cube") and "Cálido_ prueba" in path
    table = load_cube(path)
    assert np.abs(table - bake(color, 33)).max() < 1e-5  # la misma tabla que usa la exportación
    # Aplicada con FFmpeg (como lo haría otro programa) da el color del modelo en las barras de prueba.
    bars = tmp_path / "barras.png"
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "smptebars=s=320x240",
                    "-frames:v", "1", str(bars)], check=True)  # fmt: skip
    graded = tmp_path / "corregido.png"
    lut_arg = str(path).replace("\\", "/").replace(":", "\\:")
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-i", str(bars), "-vf",
                    f"format=rgb24,lut3d=file='{lut_arg}'", str(graded)], check=True)  # fmt: skip
    expected = grade(_png(bars).reshape(-1, 3) / 255.0, color) * 255.0
    assert np.abs(_png(graded).reshape(-1, 3) - expected).max() <= 3
    no_color = client.post("/api/project/edit", json={"op": "clip.update", "clip_ids": [clip_id], "params": {"color": None}},
                           headers=H)  # fmt: skip
    assert no_color.status_code == 200
    r = client.post("/api/color/export-lut", json={"clip_id": clip_id}, headers=H)
    assert r.json()["code"] == "color.nothing_to_export"


@pytest.mark.integration
def test_a_batch_exports_several_formats_and_rejects_the_whole_batch_if_one_is_wrong(client, media_files):
    _api_project(client, media_files)
    base = {"profile_id": "review-540p", "name": "lote"}
    bad = client.post("/api/project/export/batch", json={"items": [{**base, "container": "mp4"}, {**base, "chapters": True}]},
                      headers=H)  # fmt: skip
    assert bad.json()["code"] == "render.no_chapters"
    assert not [j for j in client.get("/api/jobs", headers=H).json()["jobs"] if j["type"] == "render.export"]
    r = client.post("/api/project/export/batch", json={"items": [{**base, "container": c} for c in ("mp4", "webm", "wav")]},
                    headers=H)  # fmt: skip
    assert r.status_code == 200, r.text
    jobs = _wait_jobs(client, [j["id"] for j in r.json()["jobs"]])
    assert all(j["status"] == "done" and j["result"]["ok"] for j in jobs), [j.get("error") for j in jobs]
    paths = [j["result"]["path"] for j in jobs]
    assert [p.rsplit(".", 1)[1] for p in paths] == ["mp4", "webm", "wav"] and len(set(paths)) == 3


@pytest.mark.integration
def test_frame_and_chapter_bar_through_the_api(client, media_files):
    _api_project(client, media_files)
    r = client.post("/api/project/frame", json={"time": SEC}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["path"].endswith(".png") and _png(r.json()["path"]).size == 320 * 240 * 3  # tamaño del proyecto
    assert client.post("/api/project/chapters/bar", headers=H).json()["code"] == "chapters.too_few"
    client.post("/api/project/edit", json={"op": "marker.add", "time": SEC + SEC // 2, "name": "B"}, headers=H)
    r = client.post("/api/project/chapters/bar", headers=H)
    assert r.status_code == 200, r.text
    tracks = r.json()["document"]["timeline"]["tracks"]
    bar = next(c for t in tracks if t["kind"] == "graphics" for c in t["clips"])
    assert bar["name"] == "Barra de capítulos" and bar["duration"] == 3 * SEC


def test_frames_outside_the_timeline_are_refused(media_files, tmp_path):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=SEC)
    with pytest.raises(VeditError):
        save_frame(doc, 2 * SEC, tmp_path, tmp_path / "t", "fuera")
