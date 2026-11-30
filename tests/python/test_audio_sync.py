"""Fase 12: sincronizar una grabación externa con el sonido de la cámara (correlación PHAT, sin modelos).

La «voz» de prueba es ruido con sílabas al azar (no se repite: con audio que se repite no hay un único encaje). La prueba
de API exporta el montaje y comprueba que el audio externo colocado suena alineado con el de la cámara."""

import subprocess

import numpy as np
import pytest
from audio_helpers import SR, stereo, write_wav
from fastapi.testclient import TestClient
from test_api_edit import wait_jobs
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.audio import analysis, sync
from vedit_engine.media import ffmpeg

H = {TOKEN_HEADER: "t"}


def babble(seconds: float, seed: int = 7, sr: int = SR) -> np.ndarray:
    """Ruido filtrado con sílabas de duración y pausa al azar: dinámica de habla sin repetirse."""
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    noise = np.convolve(rng.normal(0, 1, n), np.ones(8) / 8, "same")
    env = np.zeros(n)
    i = 0
    while i < n:
        length = int(rng.uniform(0.08, 0.3) * sr)
        env[i : i + length] = rng.uniform(0.3, 1.0) * np.hanning(min(length, n - i))
        i += length + int(rng.uniform(0.02, 0.4) * sr)
    return noise * env * 0.2


def camera_version(x: np.ndarray, seed: int = 9) -> np.ndarray:
    """Lo mismo oído desde la cámara: más bajo, con un eco a 25 ms, sin graves y con ruido de fondo."""
    rng = np.random.default_rng(seed)
    d = int(0.025 * SR)
    y = 0.3 * x + 0.12 * np.concatenate([np.zeros(d), x[:-d]])
    y = y - np.convolve(y, np.ones(40) / 40, "same")
    return y + rng.normal(0, 0.004, len(y))


def at4k(x: np.ndarray, tmp_path, name: str) -> np.ndarray:
    """Como lo lee el servicio: WAV a 48 kHz decodificado a 4 kHz por FFmpeg."""
    return analysis.decode_pcm(write_wav(tmp_path / f"{name}.wav", stereo(x)), sr=sync.SR, channels=1)[:, 0]


@pytest.mark.integration
@pytest.mark.parametrize("true_s", [0.0, 7.31372, 41.25])
def test_offset_is_found_with_sub_millisecond_precision(tmp_path, true_s):
    rec = babble(60)
    start = round(true_s * SR)  # el desfase real, al 1/48000 s
    cam = camera_version(rec[start : start + 15 * SR])
    r = sync.find_offset(at4k(cam, tmp_path, "cam"), at4k(rec, tmp_path, "rec"))
    assert r["reliable"], r
    assert abs(r["offset_s"] - start / SR) < 0.001, (r["offset_s"], start / SR)  # medido: < 0,3 ms


@pytest.mark.integration
def test_a_recorder_started_after_the_camera_gives_a_negative_offset(tmp_path):
    rec = babble(40)
    cam = camera_version(np.concatenate([babble(2.5, seed=3), rec[: 20 * SR]]))  # la grabadora arrancó 2,5 s tarde
    r = sync.find_offset(at4k(cam, tmp_path, "cam"), at4k(rec, tmp_path, "rec"))
    assert r["reliable"] and abs(r["offset_s"] + 2.5) < 0.001, r


@pytest.mark.integration
def test_unrelated_or_repeating_audio_is_not_trusted(tmp_path):
    rec = babble(40)
    other = at4k(camera_version(babble(15, seed=99)), tmp_path, "otra")  # otra conversación
    assert not sync.find_offset(other, at4k(rec, tmp_path, "rec"))["reliable"]
    loop = np.tile(babble(5, seed=5), 8)  # un bucle de 5 s: encaja igual en varios sitios
    r = sync.find_offset(at4k(camera_version(loop[3 * SR : 13 * SR]), tmp_path, "c"), at4k(loop, tmp_path, "l"))
    assert not r["reliable"] and r["ratio"] < sync.MIN_RATIO, r
    silence = sync.find_offset(np.zeros(10 * sync.SR), at4k(rec, tmp_path, "rec2"))
    assert not silence["reliable"]


def _camera_clip(path, audio: np.ndarray, tmp_path) -> None:
    """Vídeo de cámara (barras) con `audio` como sonido."""
    wav = write_wav(tmp_path / "cam_audio.wav", stereo(audio))
    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"smptebars=s=320x240:r=30:d={len(audio) / SR:.3f}", "-i", str(wav), "-c:v", "libx264", "-crf", "30",
                    "-c:a", "pcm_s16le", "-shortest", str(path)], check=True)  # fmt: skip


@pytest.mark.integration
def test_api_places_the_recording_linked_mutes_the_camera_and_the_export_is_in_sync(tmp_path):
    rec = babble(60)
    true = 12.3456
    cam_audio = camera_version(rec[round(true * SR) : round(true * SR) + 20 * SR])
    cam_file = tmp_path / "camara.mov"
    _camera_clip(cam_file, cam_audio, tmp_path)
    rec_file = write_wav(tmp_path / "grabadora.wav", stereo(rec))
    app = create_app(Settings(token="t", data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        c.post("/api/projects", json={"name": "Sincronía"}, headers=H)
        media = c.post("/api/project/media/import", json={"paths": [str(cam_file), str(rec_file)]}, headers=H).json()["imported"]
        cam_m, rec_m = (next(m for m in media if m["kind"] == k) for k in ("video", "audio"))
        clip = c.post("/api/project/edit", json={"op": "clip.add", "media_id": cam_m["id"], "start": 2 * SEC}, headers=H)
        cid = clip.json()["info"]["clip_id"]
        bad = c.post("/api/audio/sync", json={"clip_id": cid, "media_id": cam_m["id"]}, headers=H)
        assert bad.status_code == 400 and bad.json()["code"] == "audio.sync_media"
        r = c.post("/api/audio/sync", json={"clip_id": cid, "media_id": rec_m["id"]}, headers=H)
        assert r.status_code == 200, r.text
        assert abs(r.json()["offset_s"] - true) < 0.001
        doc = c.get("/api/project", headers=H).json()["document"]
        clips = {x["media_id"]: (t, x) for t in doc["timeline"]["tracks"] for x in t["clips"]}
        (_, vclip), (at, aclip) = clips[cam_m["id"]], clips[rec_m["id"]]
        assert at["kind"] == "audio" and aclip["timeline_start"] == 2 * SEC and aclip["duration"] == vclip["duration"]
        assert abs(aclip["source_in"] / SEC - true) < 0.001
        assert aclip["link"] == vclip["link"] and vclip["params"]["mute_audio"] is True
        assert c.get("/api/project/history", headers=H).json()["history"][0]["label"] == "Sincronizar audio externo"
        # Exportado: lo que suena (la grabadora) coincide con lo que grabó la cámara en ese momento.
        (tmp_path / "out").mkdir()
        out = c.post("/api/project/export", json={"profile_id": "review-540p", "folder": str(tmp_path / "out")}, headers=H)
        assert out.status_code == 200, out.text
        (j,) = wait_jobs(c, types={"render.export"})
        assert j["status"] == "done", j["error"]
        mix = analysis.decode_pcm(j["result"]["path"], start_s=2.0, duration_s=15, sr=sync.SR, channels=1)[:, 0]
        check = sync.find_offset(at4k(cam_audio[: 15 * SR], tmp_path, "ref"), mix)
        assert check["reliable"] and abs(check["offset_s"]) < 0.001, check  # en sincronía con la imagen
        c.post("/api/project/undo", headers=H)
        doc = c.get("/api/project", headers=H).json()["document"]
        assert [x["media_id"] for t in doc["timeline"]["tracks"] for x in t["clips"]] == [cam_m["id"]]
        assert "mute_audio" not in (doc["timeline"]["tracks"][0]["clips"][0].get("params") or {})
