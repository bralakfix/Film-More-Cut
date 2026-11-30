"""Audio por la API (Fase 5): medidores, reducción de ruido con A/B y ducking automático guiado por VAD, contra la
verdad conocida del audio (habla sintética con tramos de voz y silencios de duración conocida)."""

import copy
from pathlib import Path

import numpy as np
import pytest
from audio_helpers import SR, stereo, white_noise, write_wav
from fastapi.testclient import TestClient
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine import automation as au
from vedit_engine.audio import analysis
from vedit_engine.render import ExportSettings, build_plan, run_export

pytestmark = pytest.mark.integration
H = {TOKEN_HEADER: "t"}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    data = tmp_path_factory.mktemp("audio")
    app = create_app(Settings(token="t", data_dir=data, models_dir=data / "models"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def post(client, path, **body):
    r = client.post(path, json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def edit(client, **body):
    return post(client, "/api/project/edit", **body)


def doc_of(client):
    return client.get("/api/project", headers=H).json()["document"]


@pytest.fixture
def mix_project(client, messy_files, tmp_path):
    """Voz (habla con silencios conocidos) en una pista de video y música constante (ruido rosa suave) en una de música."""
    post(client, "/api/projects", name="Audio")
    music = write_wav(tmp_path / "music.wav", stereo(white_noise(26, rms_db=-24, seed=5) * 1.0))
    r = post(client, "/api/project/media/import", paths=[str(messy_files["mp4"]), str(music)])
    assert not r["errors"], r["errors"]
    ids = {Path(m["path"]).name: m["id"] for m in r["imported"]}
    voice = edit(client, op="clip.add", media_id=ids["messy.mp4"], start=0)
    mus = edit(client, op="clip.add", media_id=ids["music.wav"], start=0, duration=int(messy_files["duration"] * SEC))
    track = next(
        t for t in doc_of(client)["timeline"]["tracks"] if t["clips"] and t["clips"][0]["id"] == mus["info"]["clip_id"]
    )
    assert track["kind"] == "audio"  # el primer audio nuevo va a una pista de audio: se cambia a música
    return {"voice": voice["info"]["clip_id"], "music": mus["info"]["clip_id"], "music_track": track["id"], "ids": ids}


def to_music_track(client, mix):
    """El clip de música se pasa a una pista de tipo música (donde el ducking lo busca por defecto)."""
    new_track = edit(client, op="track.add", kind="music")["info"]["track_id"]
    edit(client, op="clip.move", clip_id=mix["music"], start=0, track_id=new_track)
    return new_track


def render_music_only(client, mix, tmp_path, name):
    doc = copy.deepcopy(doc_of(client))
    for t in doc["timeline"]["tracks"]:
        if t["kind"] == "video":
            t["muted"] = True  # solo suena la música
    st = ExportSettings(width=320, height=240, fps=None, encoder="libx264", quality="low", fit="contain")
    plan = build_plan(doc, st)
    return run_export(plan, tmp_path / "exp", tmp_path / "tmp", name)["path"]


def window_db(path, a, b):
    x = analysis.decode_pcm(path)
    return analysis.db(float(np.sqrt(np.mean(x[int(a * SR) : int(b * SR)] ** 2))))


def test_vad_finds_the_speech_spans_of_the_known_audio(messy_files):
    from vedit_ai.audio import speech_spans

    found = speech_spans(messy_files["wav"])
    truth = [(s["start"], s["end"]) for s in messy_files["spans"] if s["kind"] in ("k", "x")]
    for a, b in truth:
        covered = sum(max(0, min(b, fe) - max(a, fs)) for fs, fe in found)
        assert covered >= 0.9 * (b - a), f"voz {a:.2f}–{b:.2f} s cubierta solo {covered / (b - a):.0%}"
    # Falsos positivos: en los silencios largos (≥ 1,5 s) no se detecta voz
    for s in messy_files["spans"]:
        if s["kind"] == "s" and s["end"] - s["start"] >= 1.5:
            lo, hi = s["start"] + 0.3, s["end"] - 0.3
            wrong = sum(max(0, min(hi, fe) - max(lo, fs)) for fs, fe in found)
            assert wrong <= 0.1, f"voz inventada en el silencio {s['start']:.1f}–{s['end']:.1f}"


def test_ducking_lowers_the_music_under_the_voice_and_restores_it_in_the_gaps(
    client, mix_project, messy_files, tmp_path
):
    to_music_track(client, mix_project)
    before = copy.deepcopy(doc_of(client))
    res = post(client, "/api/audio/duck", duck_db=-14.0)
    assert res["ducked"] == 1 and res["speech_spans"] >= 5 and res["options"]["duck_db"] == -14.0
    clip = next(c for t in doc_of(client)["timeline"]["tracks"] for c in t["clips"] if c["id"] == mix_project["music"])
    pts = clip["automation"]["volume_db"]
    assert pts[0]["t"] == 0 and all(p["v"] in (0.0, -14.0) for p in pts) and len(pts) >= 8
    # La curva guardada baja bajo cada tramo de voz y vuelve en los huecos largos
    for s in messy_files["spans"]:
        mid = int((s["start"] + s["end"]) / 2 * SEC)
        if s["kind"] in ("k", "x"):
            assert au.value_at(pts, mid) <= -13.9, f"la música no baja bajo «{s['text']}»"
        elif s["end"] - s["start"] >= 2.0:
            assert au.value_at(pts, mid) >= -0.5, f"la música no vuelve en el silencio {s['start']:.1f}–{s['end']:.1f}"

    # Medido en el audio exportado (solo la música): ≥ 12 dB menos bajo la voz, nivel original en los silencios largos
    path = render_music_only(client, mix_project, tmp_path, "duck")
    spans = messy_files["spans"]
    base = window_db(path, 2.1, 3.7)  # dentro de la voz (1,6–3,86 s)… se compara con un silencio largo más abajo
    silence = next(
        s for s in spans if s["kind"] == "s" and s["end"] - s["start"] >= 2.0 and s["start"] > 5
    )  # 6,85–9,05
    quiet_level = window_db(path, silence["start"] + 1.0, silence["end"] - 0.8)  # fuera de rampas
    for s in spans:
        if s["kind"] in ("k",) and s["end"] - s["start"] >= 1.8:
            level = window_db(path, s["start"] + 0.4, s["end"] - 0.3)
            assert quiet_level - level >= 12.0, f"bajo «{s['text']}»: solo {quiet_level - level:.1f} dB de reducción"
    assert base < quiet_level - 12
    tail = next(s for s in spans if s["kind"] == "s" and s["start"] > 21)  # silencio final de 3,2 s
    assert abs(window_db(path, tail["start"] + 1.4, tail["end"] - 0.1) - quiet_level) <= 1.0
    # Una sola operación deshacible
    last = client.get("/api/project/history", headers=H).json()["history"][0]
    assert last["label"].startswith("Bajar la música bajo la voz")
    client.post("/api/project/undo", headers=H)
    assert doc_of(client) == before


def test_ducking_requires_voice_and_music_and_respects_explicit_clips(client, mix_project):
    err = client.post("/api/audio/duck", json={}, headers=H)
    assert (
        err.status_code == 400 and err.json()["code"] == "audio.no_music"
    )  # el clip está en una pista de audio, no de música
    ok = post(
        client,
        "/api/audio/duck",
        music_clip_ids=[mix_project["music"]],
        voice_clip_ids=[mix_project["voice"]],
        release_s=1.0,
    )
    assert ok["options"]["release_s"] == 1.0 and ok["ducked"] == 1
    assert (
        client.post(
            "/api/audio/duck", json={"music_clip_ids": [mix_project["music"]], "voice_clip_ids": ["nope"]}, headers=H
        ).json()["code"]
        == "audio.no_voice"
    )
    assert (
        client.post(
            "/api/audio/duck", json={"music_clip_ids": [mix_project["music"]], "duck_db": 3}, headers=H
        ).status_code
        == 400
    )


def test_denoise_measures_the_floor_and_the_ab_preview_proves_the_reduction(client, tmp_path):
    from audio_helpers import voice_like

    post(client, "/api/projects", name="Ruido")
    noisy = write_wav(tmp_path / "noisy.wav", stereo(voice_like(12, -24) + white_noise(12, -46)))
    r = post(client, "/api/project/media/import", paths=[str(noisy)])
    cid = edit(client, op="clip.add", media_id=r["imported"][0]["id"], start=0)["info"]["clip_id"]
    # Sin procesamiento no hay nada que comparar
    assert client.post("/api/audio/ab", json={"clip_id": cid}, headers=H).json()["code"] == "audio.no_processing"
    res = post(client, "/api/audio/denoise", clip_ids=[cid], amount_db=24)
    assert -50 < res["noise_floor_db"] < -42  # el ruido real era ≈ −46 dB
    params = next(c for t in doc_of(client)["timeline"]["tracks"] for c in t["clips"])["params"]
    assert params["denoise_db"] == 24 and params["denoise_floor_db"] == res["noise_floor_db"]
    ab = post(client, "/api/audio/ab", clip_id=cid, start_s=1.0, duration_s=6.0)
    assert ab["stats"]["noise_floor_before_db"] - ab["stats"]["noise_floor_after_db"] >= 8
    assert ab["stats"]["rms_after_db"] > ab["stats"]["rms_before_db"] - 3  # la voz se conserva
    for which in ("a", "b"):
        r = client.get(f"/api/audio/ab/{ab['key']}/{which}.wav", headers=H)
        assert r.status_code == 200 and r.content[:4] == b"RIFF"
    assert client.get("/api/audio/ab/zzz/a.wav", headers=H).status_code == 400
    again = post(client, "/api/audio/ab", clip_id=cid, start_s=1.0, duration_s=6.0)
    assert again["key"] == ab["key"]  # misma comparación, misma caché
    # Desactivar quita los parámetros (deshacible como cualquier edición)
    post(client, "/api/audio/denoise", clip_ids=[cid], amount_db=0)
    assert "denoise_db" not in next(c for t in doc_of(client)["timeline"]["tracks"] for c in t["clips"]).get(
        "params", {}
    )


def test_meters_report_loudness_peak_clipping_and_match_the_exported_mix(client, tmp_path):
    post(client, "/api/projects", name="Medidores")
    loud = np.clip(
        np.concatenate([np.zeros(SR // 2), 1.6 * np.sin(2 * np.pi * 300 * np.arange(3 * SR) / SR), np.zeros(SR // 2)]),
        -1,
        1,
    )
    wav = write_wav(tmp_path / "sat.wav", stereo(loud))
    r = post(client, "/api/project/media/import", paths=[str(wav)])
    cid = edit(client, op="clip.add", media_id=r["imported"][0]["id"], start=0)["info"]["clip_id"]
    rep = client.get(f"/api/audio/clip/{cid}/analyze", headers=H).json()
    assert rep["clipping"]["runs"] > 100 and rep["sample_peak_db"] >= -0.1 and rep["true_peak_dbtp"] >= -0.5
    assert rep["integrated_lufs"] is not None and rep["duration_s"] == pytest.approx(4.0, abs=0.05)
    # El medidor del montaje (con volumen del clip aplicado) coincide con lo realmente exportado (±0,5 LU)
    edit(client, op="clip.update", clip_id=cid, params={"volume_db": -9})
    mix = client.get("/api/audio/project/analyze", headers=H).json()
    path = run_export(
        build_plan(
            doc_of(client),
            ExportSettings(width=320, height=240, fps=None, encoder="libx264", quality="low", fit="contain"),
        ),
        tmp_path / "e",
        tmp_path / "t",
        "m",
    )["path"]
    exported = analysis.measure_loudness(path)
    assert abs(mix["integrated_lufs"] - exported["integrated_lufs"]) <= 0.7, (
        mix["integrated_lufs"],
        exported["integrated_lufs"],
    )
    assert mix["sample_peak_db"] == pytest.approx(rep["sample_peak_db"] - 9, abs=1.0) and mix["clipping"]["runs"] == 0
    assert client.get("/api/audio/clip/nope/analyze", headers=H).status_code == 400
