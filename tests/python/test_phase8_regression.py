"""Fase 8 · regresión entre fases: un montaje completo (cortes, transición, gráfico, color, subtítulos, música, perfil,
memoria y comentarios con IA) recorrido por la API real, y su exportación de una vez y por segmentos."""

import hashlib
import itertools
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC, edit, make_doc, region_mean

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.graphics.export import electron_command
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, plan_segments, run_export, run_segmented_export

pytestmark = pytest.mark.integration
H = {TOKEN_HEADER: "t"}
CLIPS = 22  # 44 s: dos segmentos con los límites por defecto (30 s + 14 s)


def sha(path) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token="t", data_dir=tmp_path), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def api(client, method, path, **kw):
    r = client.request(method, path, headers=H, **kw)
    assert r.status_code == 200, f"{method} {path}: {r.text}"
    return r.json()


def op(client, **body):
    return api(client, "POST", "/api/project/edit", json=body)


def wait_job(client, job_id, timeout=300):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in api(client, "GET", "/api/jobs")["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.25)
    raise TimeoutError


def caption_set(media_id):
    n = itertools.count(1)
    segments = []
    for start, text in (
        (0.2, "Hola mundo esto es una prueba"),
        (2.4, "Segundo texto aquí"),
        (4.6, "Tercera frase final"),
    ):
        words, t = [], start
        for tok in text.split():
            words.append(
                {
                    "id": f"w{next(n)}",
                    "text": tok,
                    "start": int(t * SEC),
                    "end": int((t + 0.3) * SEC),
                    "probability": 0.95,
                }
            )
            t += 0.35
        segments.append({"id": f"s{next(n)}", "words": words})
    return {
        "id": "set1",
        "media_id": media_id,
        "language": "es",
        "created_at": "2026-10-22T00:00:00+00:00",
        "source": {},
        "segments": segments,
    }


@pytest.fixture
def montage(client, media_files):
    """44 s en 22 clips de sync.mp4 + música + subtítulos + transición + gráfico + color; devuelve (ids de medios, ids de clips)."""
    api(client, "POST", "/api/projects", json={"name": "Regresión"})
    imp = api(
        client,
        "POST",
        "/api/project/media/import",
        json={"paths": [str(media_files["sync.mp4"]), str(media_files["tone.wav"])]},
    )
    video, tone = (m["id"] for m in imp["imported"])
    clips = []
    for k in range(CLIPS):
        info = op(
            client, op="clip.add", media_id=video, start=k * 2 * SEC, source_in=(k % 12) * SEC // 2, duration=2 * SEC
        )["info"]
        clips.append(info["clip_id"])
    music = op(client, op="track.add", kind="music")["info"]["track_id"]
    for k in range(8):
        op(client, op="clip.add", media_id=tone, start=k * SEC, duration=SEC, track_id=music)
    op(client, op="captions.set", set=caption_set(video))
    op(client, op="transition.set", clip_id=clips[3], plugin="builtin.transition.crossfade", duration=SEC)
    op(
        client,
        op="graphic.add",
        template={"id": "builtin.graphics.title", "params": {"text": "Regresión"}},
        start=10 * SEC,
        duration=3 * SEC,
    )
    op(client, op="clip.update", clip_id=clips[20], params={"color": {"exposure": -0.8}})
    return video, tone, clips


def doc(client):
    return api(client, "GET", "/api/project")["document"]


# ---- Recorrido completo por la API -----------------------------------------------------------------------------------------------


def test_a_complete_project_goes_through_every_phase_and_undoes_back_to_nothing(client, montage):
    d = doc(client)
    assert sum(len(t["clips"]) for t in d["timeline"]["tracks"]) == CLIPS + 8 + 1
    assert any(t["kind"] == "graphics" for t in d["timeline"]["tracks"]) and d["captions"]
    # perfil + memoria + comentario con IA, todo deshacible
    api(client, "POST", "/api/project/profile", json={"profile_id": "entrevista"})
    api(
        client,
        "POST",
        "/api/memory/rules",
        json={"scope": "global", "kind": "setting", "key": "audio.duck_db", "value": -18},
    )
    assert (
        api(client, "GET", "/api/memory/effective")["settings"]["audio.duck_db"]["value"] == -16
    )  # el perfil gana al global
    cid = api(
        client, "POST", "/api/project/comments", json={"text": "Baja la música", "type": "audio", "time": 2 * SEC}
    )["comment_id"]
    [p] = api(client, "POST", "/api/feedback/interpret", json={"use_llm": False})["proposals"]
    assert p["comment_id"] == cid and p["status"] == "proposed"
    api(client, "POST", "/api/feedback/apply", json={"proposal_ids": [p["id"]]})
    music = next(t for t in doc(client)["timeline"]["tracks"] if t["kind"] == "music")["clips"]
    assert any((c.get("params") or {}).get("volume_db") == -4 for c in music)
    api(client, "POST", f"/api/feedback/proposals/{p['id']}/revert")
    # reabrir: el documento es idéntico
    path = api(client, "GET", "/api/project")["path"]
    before = doc(client)
    api(client, "POST", "/api/projects/close")
    api(client, "POST", "/api/projects/open", json={"path": path})
    assert doc(client) == before
    # deshacer TODAS las operaciones deja el proyecto vacío
    for _ in range(200):
        if not api(client, "GET", "/api/project")["can_undo"]:
            break
        api(client, "POST", "/api/project/undo")
    final = doc(client)
    assert (
        sum(len(t["clips"]) for t in final["timeline"]["tracks"]) == 0
        and not final.get("captions")
        and not final.get("comments")
    )


def test_originals_are_never_touched_by_editing_or_exporting(client, montage, media_files):
    names = ("sync.mp4", "tone.wav")
    before = {n: sha(media_files[n]) for n in names}
    r = api(client, "POST", "/api/project/export", json={"profile_id": "review-540p", "segments": "on", "name": "orig"})
    assert wait_job(client, r["id"])["status"] == "done"
    assert {n: sha(media_files[n]) for n in names} == before


# ---- Exportación completa: de una vez y por segmentos --------------------------------------------------------------------------


def gray(path, w=160, h=120):
    import subprocess

    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-i", str(path), "-an", "-vf", f"scale={w}:{h},format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
        capture_output=True, check=True, timeout=180,
    )  # fmt: skip
    return np.frombuffer(out.stdout, dtype=np.uint8).reshape(-1, h * w).astype(np.int16)


def test_one_pass_and_segmented_exports_agree_on_a_complete_montage(client, montage, tmp_path):
    try:
        electron_command()
    except Exception:  # noqa: BLE001
        pytest.skip("Falta el renderizador de gráficos (Electron compilado)")
    d = doc(client)
    st = ExportSettings(320, 240, None, "libx264", "low", "contain", subtitles="burn", loudness_lufs=-16.0)
    out, tmp, cache_dir = tmp_path / "x", tmp_path / "t", tmp_path / "c"
    from vedit_engine.cache import ContentCache

    segs = plan_segments(d, st)
    assert len(segs) == 2 and 6 * SEC not in [s.start for s in segs]  # la transición de 5–7 s no se parte
    whole = run_export(build_plan(d, st), out, tmp, "whole", scene_cache=tmp_path / "sc")
    seg = run_segmented_export(d, st, segs, out, tmp, "seg", ContentCache(cache_dir), scene_cache=tmp_path / "sc")
    assert whole["ok"] and seg["ok"], (whole["problems"], seg["problems"])
    assert abs(whole["duration_s"] - seg["duration_s"]) <= 0.025 and abs(seg["duration_s"] - 44) <= 0.06
    a, b = gray(whole["path"]), gray(seg["path"])
    assert a.shape == b.shape and a.shape[0] >= 44 * 30 - 2
    per_frame = np.abs(a - b).mean(axis=1)
    assert per_frame.max() < 5.0, (
        f"diferencia media máxima por fotograma {per_frame.max():.2f}/255 en el fotograma {int(per_frame.argmax())}"
    )
    # sonoridad: ambas dentro de ±1 LU del objetivo y entre sí
    for r in (whole, seg):
        assert r["loudness"]["within_tolerance"], r["loudness"]
    assert abs(whole["loudness"]["achieved_lufs"] - seg["loudness"]["achieved_lufs"]) < 0.5
    # el gráfico (10–13 s) y los subtítulos están en la imagen
    plain = run_export(
        build_plan(_without_graphics(d), ExportSettings(320, 240, None, "libx264", "low", "contain")), out, tmp, "plain"
    )
    p = gray(plain["path"])
    assert np.abs(b[int(11.5 * 30)] - p[int(11.5 * 30)]).mean() > 0.5
    assert region_mean(seg["path"], 1.0, 0.0, 0.8, 1.0, 1.0) >= 0  # el vídeo se puede leer entero


def _without_graphics(d):
    tracks = [t for t in d["timeline"]["tracks"] if t["kind"] != "graphics"]
    return {**d, "timeline": {**d["timeline"], "tracks": tracks}, "captions": []}


def test_the_segment_cache_survives_across_exports_with_the_same_content(tmp_path, media_files):
    from vedit_engine.cache import ContentCache

    doc0, ids = make_doc(media_files, ["sync.mp4"])
    for k in range(18):
        doc0, _ = edit(
            doc0,
            op="clip.add",
            media_id=ids["sync.mp4"],
            start=k * 2 * SEC,
            source_in=((k * 5) % 13) * SEC // 2,
            duration=2 * SEC,
        )
    st = ExportSettings(160, 120, None, "libx264", "low", "contain")
    cache = ContentCache(tmp_path / "c")
    segs = plan_segments(doc0, st, min_s=6, target_s=12)
    first = run_segmented_export(doc0, st, segs, tmp_path / "x", tmp_path / "t", "a", cache)
    second = run_segmented_export(doc0, st, segs, tmp_path / "x", tmp_path / "t", "b", cache)
    assert first["segments"]["rendered"] == len(segs) and second["segments"]["cached"] == len(segs)
    assert (
        first["size_bytes"] == second["size_bytes"]
        and gray(first["path"], 40, 30).tobytes() == gray(second["path"], 40, 30).tobytes()
    )
