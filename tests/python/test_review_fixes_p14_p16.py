"""Correcciones de la revisión de los aportes de Antigravity (Fases 14 y 16, 2026-11-02): la pantalla dividida mueve
también lo vinculado (el audio no se desincroniza) y no rompe grupos ajenos; la limpieza de caché no se hace con tareas
en marcha."""

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC, edit, make_doc

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.jobs.queue import JobQueue
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.timeline import TimelineError


@pytest.fixture
def two_clips(media_files):
    doc, ids = make_doc({"a": media_files["sync.mp4"], "b": media_files["sync.mp4"]}, ["a", "b"])
    doc, a = edit(doc, op="clip.add", media_id=ids["a"], start=0, duration=2 * SEC)
    doc, b = edit(doc, op="clip.add", media_id=ids["b"], start=5 * SEC, duration=2 * SEC)
    return doc, a["clip_id"], b["clip_id"]


def _clip(doc, cid):
    return next((t, c) for t in doc["timeline"]["tracks"] for c in t["clips"] if c["id"] == cid)


def test_split_screen_moves_the_linked_audio_with_its_video(two_clips):
    doc, a, b = two_clips
    doc, info = edit(doc, op="clip.detach_audio", clip_ids=[b])
    audio = info["clip_ids"][0]
    doc, _ = edit(doc, op="clip.split_screen", clip_ids=[a, b], layout="2h")
    (_, video), (track, sound) = _clip(doc, b), _clip(doc, audio)
    assert video["timeline_start"] == 0 and sound["timeline_start"] == 0  # antes: el vídeo a 0 y el audio se quedaba en 5 s
    assert track["kind"] == "audio" and sound["link"] == video["link"]  # sigue vinculado


def test_split_screen_refuses_to_break_a_group_and_to_overlap_the_audio(two_clips):
    doc, a, b = two_clips
    doc, c = edit(doc, op="clip.add", media_id=doc["media"][0]["id"], start=10 * SEC, duration=SEC)
    grouped, _ = edit(doc, op="clip.group", clip_ids=[b, c["clip_id"]])
    with pytest.raises(TimelineError) as e:
        edit(grouped, op="clip.split_screen", clip_ids=[a, b], layout="2h")
    assert e.value.code == "timeline.grouped"
    # El audio vinculado no cabe donde tendría que ir (hay otro audio en ese tramo): se avisa en vez de desincronizar.
    doc, _ = edit(doc, op="clip.detach_audio", clip_ids=[b])
    audio_track = next(t for t in doc["timeline"]["tracks"] if t["kind"] == "audio")
    doc, _ = edit(doc, op="clip.add", media_id=doc["media"][0]["id"], start=0, duration=2 * SEC, track_id=audio_track["id"])
    with pytest.raises(TimelineError) as e:
        edit(doc, op="clip.split_screen", clip_ids=[a, b], layout="2h")
    assert e.value.code == "timeline.overlap"


def test_cache_is_not_emptied_while_a_task_is_running(tmp_path, monkeypatch):
    app = create_app(Settings(token="t", data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        h = {TOKEN_HEADER: "t"}
        seg = tmp_path / "data" / "cache" / "segments"
        seg.mkdir(parents=True, exist_ok=True)
        (seg / "seg1.mp4").write_bytes(b"s" * 1024)
        monkeypatch.setattr(JobQueue, "list", lambda self, *a, **k: [{"id": "x", "status": "running", "type": "render.export"}])
        r = c.post("/api/system/cache/evict", json={"max_bytes": 0}, headers=h)
        assert r.status_code == 409 and r.json()["code"] == "cache.busy"
        assert (seg / "seg1.mp4").is_file()  # no se borró nada
        monkeypatch.undo()
        assert c.post("/api/system/cache/evict", json={"max_bytes": 0}, headers=h).status_code == 200
        assert not (seg / "seg1.mp4").exists()
