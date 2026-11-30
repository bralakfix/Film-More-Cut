"""Fase 16: optimización, política de VRAM, gestión de caché, pruebas de estrés en proyectos largos y resiliencia."""

from __future__ import annotations

import sqlite3
import time

import pytest
from fastapi.testclient import TestClient
from p6_helpers import solid_video
from timeline_helpers import SEC, edit, make_doc

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.jobs.queue import JobQueue, JobType
from vedit_backend.settings import Settings
from vedit_core.capabilities import Capability, CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine import system
from vedit_engine.cache import ContentCache, touch_age
from vedit_engine.media.probe import probe
from vedit_engine.render import ExportSettings, should_segment

H = {TOKEN_HEADER: "secreto"}


def _fake_registry() -> CapabilityRegistry:
    reg = CapabilityRegistry()
    reg.register(
        "fake",
        "M05",
        lambda: [Capability("ffmpeg", "M05", "FFmpeg", "available", provides=["filter.xfade"])],
    )
    return reg


def test_vram_budget_policy_and_fallback():
    """Evalúa el presupuesto de VRAM con margen de seguridad (768 MB) cuando hay holgura, presión externa o sin GPU."""
    # RTX 3060 12 GB con 2 GB en uso -> 10240 MB libres, 9472 MB utilizables
    gpus_ok = [{"name": "RTX 3060", "driver": "560.0", "vram_total_mb": 12288, "vram_used_mb": 2048}]
    res_ok = system.check_vram_budget(2200, gpus=gpus_ok)
    assert res_ok["fits"] is True
    assert res_ok["device"] == "gpu"
    assert res_ok["usable_mb"] == 12288 - 2048 - system.VRAM_MARGIN_MB
    assert res_ok["warning"] is None

    # GPU ocupada por otros programas: 11000 MB en uso -> 1288 MB libres, 520 MB utilizables (< 2200 MB de Qwen 2.5 3B)
    gpus_busy = [{"name": "RTX 3060", "driver": "560.0", "vram_total_mb": 12288, "vram_used_mb": 11000}]
    res_busy = system.check_vram_budget(2200, gpus=gpus_busy)
    assert res_busy["fits"] is False
    assert res_busy["device"] == "cpu"
    assert "VRAM libre insuficiente" in res_busy["warning"]

    # Modelo nativo de CPU (0 MB de VRAM requerida) siempre cabe
    res_cpu = system.check_vram_budget(0, gpus=gpus_busy)
    assert res_cpu["fits"] is True and res_cpu["device"] == "cpu"

    # Sin GPU NVIDIA
    res_none = system.check_vram_budget(1100, gpus=[])
    assert res_none["fits"] is False and res_none["device"] == "cpu"
    assert "Sin GPU NVIDIA" in res_none["warning"]


def test_cache_stats_and_safe_eviction_api(tmp_path):
    """Inspección por categorías y vaciado seguro de la caché a través del motor y de la API."""
    cache = ContentCache(tmp_path / "cache_unit", quota_bytes=1000)
    tmp1 = tmp_path / "a.tmp"
    tmp1.write_bytes(b"x" * 600)
    p1 = cache.commit(tmp1, "thumbs", "aa11", ".jpg")
    touch_age(p1, 120)

    tmp2 = tmp_path / "b.tmp"
    tmp2.write_bytes(b"y" * 600)
    p2 = cache.commit(tmp2, "waveform", "bb22", ".json")

    st = cache.stats()
    assert st["total_bytes"] == 1200 and st["files"] == 2
    assert st["by_kind"]["thumbs"]["bytes"] == 600
    assert st["by_kind"]["waveform"]["bytes"] == 600

    # Si protegemos p1 (el más antiguo), expulsa p2 para entrar en cuota
    removed = cache.evict(max_bytes=700, protect={p1})
    assert removed == [p2]
    assert p1.is_file() and not p2.is_file()

    # Prueba de los endpoints /api/system/cache y /api/system/vram
    data_dir = tmp_path / "app_data"
    with TestClient(create_app(Settings(token="secreto", data_dir=data_dir), registry=_fake_registry())) as client:
        seg_dir = data_dir / "cache" / "segments"
        seg_dir.mkdir(parents=True, exist_ok=True)
        (seg_dir / "seg1.mp4").write_bytes(b"s" * 2048)

        r_cache = client.get("/api/system/cache", headers=H)
        assert r_cache.status_code == 200
        body = r_cache.json()
        assert body["total_bytes"] >= 2048
        assert body["buckets"]["segments"]["files"] == 1

        r_evict = client.post("/api/system/cache/evict", json={"max_bytes": 0, "bucket": "segments"}, headers=H)
        assert r_evict.status_code == 200
        ev = r_evict.json()
        assert ev["removed_files"] == 1 and ev["freed_bytes"] == 2048
        assert ev["status"]["buckets"]["segments"]["bytes"] == 0

        r_vram = client.get("/api/system/vram", headers=H)
        assert r_vram.status_code == 200
        vram_data = r_vram.json()
        assert vram_data["margin_mb"] == system.VRAM_MARGIN_MB
        assert any(m["id"] == "whisper-small" for m in vram_data["models"])


def test_long_project_stress_300_clips_memory_and_segments(tmp_path):
    """Proyecto largo (300 clips, ~2,5 horas de línea de tiempo): edición, división por segmentos y memoria acotada."""
    vid = solid_video(tmp_path / "base.mp4", "red")
    doc, ids = make_doc({"v": vid}, ["v"])
    mid = ids["v"]

    t0 = time.perf_counter()
    doc, _ = edit(doc, op="track.add", kind="video")
    # Construimos 300 clips contiguos de 3 s (900 s = 15 minutos) con operaciones reales y validamos segmentación
    clips = []
    for i in range(300):
        clips.append(
            {
                "id": f"clip_{i:04d}",
                "media_id": mid,
                "source_in": 0,
                "timeline_start": i * 3 * SEC,
                "duration": 3 * SEC,
                "speed": {"num": 1, "den": 1},
                "params": {},
                "origin": "user",
            }
        )
    doc["timeline"]["tracks"][0]["clips"] = clips

    # Operaciones sobre la línea de tiempo de 300 clips: dividir, actualizar, guardar versión y planificar segmentos
    doc, _ = edit(doc, op="clip.split", time=150 * 3 * SEC + SEC, clip_ids=["clip_0150"])
    doc, _ = edit(doc, op="clip.update", clip_id="clip_0010", params={"opacity": 0.9})
    doc, _ = edit(doc, op="version.save", name="Corte de 300 clips")
    segs = should_segment(
        doc,
        ExportSettings(width=640, height=360, fps=None, encoder="libx264", quality="medium", fit="contain"),
    )
    elapsed = time.perf_counter() - t0

    assert segs is not None and len(segs) >= 15
    assert elapsed < 5.0, f"Las operaciones sobre 300 clips tardaron demasiado: {elapsed:.2f}s"
    # Presupuesto estricto de RAM: el proceso debe mantenerse muy por debajo del límite de 16 GB (< 2048 MB en test)
    rss_mb = system.process_memory_mb()
    assert 0 < rss_mb < 2048


def test_corrupted_media_and_job_recovery_resilience(tmp_path):
    """Archivos multimedia corruptos fallan con un VeditError claro y la cola recupera o marca trabajos interrumpidos."""
    corrupt = tmp_path / "corrupt.mp4"
    corrupt.write_bytes(b"NOT_A_VALID_MP4_HEADER_0000")
    with pytest.raises(VeditError) as exc:
        probe(corrupt)
    assert exc.value.code == "media.unreadable"

    # Recuperación de trabajos tras un cierre brusco (estado 'running' en la base de datos SQLite)
    db_path = tmp_path / "jobs.db"
    ran_resumable = []

    def handle_thumbs(_ctx, params):
        ran_resumable.append(params["id"])
        return {"ok": True}

    def handle_export(_ctx, _params):
        return {"ok": True}

    # Preparamos una base de datos con dos trabajos que quedaron 'running' antes de reiniciar
    q1 = JobQueue(
        db_path,
        {
            "media.thumbs": JobType(handle_thumbs, resumable=True),
            "render.export": JobType(handle_export, resumable=False),
        },
        workers=1,
    )
    q1.shutdown()

    import json

    job_res = {
        "id": "j_res",
        "type": "media.thumbs",
        "project_id": None,
        "status": "running",
        "created_at": "2026-01-01T00:00:00Z",
        "started_at": "2026-01-01T00:00:01Z",
        "finished_at": None,
        "params": {"id": "m1"},
        "progress": 0.5,
        "eta_s": None,
        "message": "A medias",
        "resources": {},
        "checkpoint": None,
        "cache_key": None,
        "result": None,
        "error": None,
    }
    job_exp = {
        **job_res,
        "id": "j_exp",
        "type": "render.export",
        "params": {},
        "progress": 0.8,
        "message": "Exportando",
    }
    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO jobs (id, seq, data) VALUES (?, ?, ?)", ("j_res", 1, json.dumps(job_res)))
        conn.execute("INSERT INTO jobs (id, seq, data) VALUES (?, ?, ?)", ("j_exp", 2, json.dumps(job_exp)))

    # Al arrancar una nueva instancia de JobQueue, 'j_exp' pasa a failed (job.interrupted) y 'j_res' se reanuda
    q2 = JobQueue(
        db_path,
        {
            "media.thumbs": JobType(handle_thumbs, resumable=True),
            "render.export": JobType(handle_export, resumable=False),
        },
        workers=1,
    )
    try:
        res_job = q2.wait("j_res", timeout=5.0)
        exp_job = q2.get("j_exp")
        assert res_job["status"] == "done" and ran_resumable == ["m1"]
        assert exp_job["status"] == "failed"
        assert exp_job["error"]["code"] == "job.interrupted"
    finally:
        q2.shutdown()
