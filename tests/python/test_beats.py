"""Fase 12: detección de ritmo (sin modelos) y marcadores en los tiempos de la música.

Señales sintéticas de tempo conocido: baterías a varios tempos y una «canción» con acordes, bajo y batería con el tiempo
y la fuerza de cada golpe humanizados. No se probó con música real (no hay en este equipo)."""

import numpy as np
import pytest
from audio_helpers import stereo, write_wav
from fastapi.testclient import TestClient
from timeline_helpers import SEC

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.audio.beats import SR, detect

H = {TOKEN_HEADER: "t"}


def _hit(kind: str, rng, sr=SR) -> np.ndarray:
    t = np.arange(int(0.25 * sr)) / sr
    if kind == "kick":
        return np.sin(2 * np.pi * (50 + 80 * np.exp(-t * 30)) * t) * np.exp(-t * 12)
    if kind == "snare":
        return rng.normal(0, 1, len(t)) * np.exp(-t * 25) * 0.4
    return rng.normal(0, 1, len(t)) * np.exp(-t * 80) * 0.15  # charles


def drums(bpm, seconds=20.0, start=0.37, jitter_s=0.0, seed=1, sr=SR, song=False):
    """Batería (bombo y caja alternos, charles en corcheas); con `song`, además acordes largos y un bajo. Devuelve
    (audio mono, tiempos reales de cada golpe en s)."""
    rng = np.random.default_rng(seed)
    x = np.zeros(int(seconds * sr))
    period = 60 / bpm
    times = []
    k = 0
    while start + k * period < seconds - 0.6:
        b = start + k * period + (rng.uniform(-jitter_s, jitter_s) if jitter_s else 0)
        times.append(b)
        gain = rng.uniform(0.7, 1.0) if song else 1.0
        for at, kind in ((b, "kick" if k % 2 == 0 else "snare"), (b, "hat"), (b + period / 2, "hat")):
            i = int(at * sr)
            h = _hit(kind, rng, sr) * gain
            x[i : i + len(h)] += h[: len(x) - i]
        k += 1
    if song:
        t = np.arange(len(x)) / sr
        roots = [220.0, 174.6, 261.6, 196.0]  # La, Fa, Do, Sol: un acorde por compás de 4 tiempos
        bar = (np.floor((t - start) / (4 * period)).astype(int)) % 4
        root = np.array(roots)[np.clip(bar, 0, 3)]
        pad = sum(np.sin(2 * np.pi * root * r * t) for r in (1, 1.26, 1.5)) * 0.05
        bass_env = np.exp(-((t - start) % period) * 6)  # el bajo toca en cada tiempo
        x += pad + np.sin(2 * np.pi * root / 2 * t) * bass_env * 0.2
    return x * 0.4 + rng.normal(0, 0.003, len(x)), np.array(times)


def _score(found: list[float], truth: np.ndarray, tol=0.025) -> tuple[float, float]:
    """(fracción de golpes reales con un tiempo detectado a menos de `tol`, mediana del error en ms)."""
    f = np.array(found)
    err = np.array([np.min(np.abs(f - b)) for b in truth])
    return float(np.mean(err < tol)), float(np.median(err) * 1000)


@pytest.mark.parametrize("bpm", [100, 120, 128, 140])
def test_drums_tempo_and_beats(bpm):
    x, truth = drums(bpm)
    r = detect(x)
    assert abs(r["bpm"] / bpm - 1) < 0.015, r["bpm"]
    hits, med = _score(r["beats"], truth)
    assert hits >= 0.95 and med < 10, (hits, med)  # medido: todos a < 25 ms, mediana ±1 ms
    assert len(r["beats"]) <= len(truth) + 1  # sin tiempos inventados en el silencio del final


@pytest.mark.parametrize("bpm", [90, 174])
def test_very_slow_or_fast_songs_may_come_out_at_double_or_half_tempo(bpm):
    """Ambigüedad conocida (la de cualquier detector de tempo): a 90 BPM con charles en corcheas puede salir 180, y a 174
    puede salir 87. Aun así, cada marcador cae en un golpe real (en el doble, también en el contratiempo)."""
    x, truth = drums(bpm)
    r = detect(x)
    assert any(abs(r["bpm"] / (bpm * f) - 1) < 0.015 for f in (0.5, 1, 2)), r["bpm"]
    grid = np.concatenate([truth, truth + 30 / bpm]) if r["bpm"] > 1.5 * bpm else truth  # corcheas si salió el doble
    f = np.array(r["beats"])
    on_grid = np.mean([np.min(np.abs(grid - b)) < 0.025 for b in f])
    assert on_grid >= 0.95, on_grid


def test_a_humanized_song_with_chords_and_bass():
    x, truth = drums(112, seconds=30, jitter_s=0.008, song=True, seed=4)
    r = detect(x)
    assert abs(r["bpm"] / 112 - 1) < 0.02, r["bpm"]
    hits, med = _score(r["beats"], truth, tol=0.03)
    assert hits >= 0.9 and med < 15, (hits, med)


def test_silence_and_a_steady_tone_give_no_beats_and_no_errors():
    assert detect(np.zeros(5 * SR))["beats"] == []
    tone = np.sin(2 * np.pi * 440 * np.arange(5 * SR) / SR) * 0.3
    assert detect(tone)["beats"] == []
    noise = np.random.default_rng(0).normal(0, 0.1, 5 * SR)
    assert detect(noise)["beats"] == []


@pytest.mark.integration
def test_api_marks_beats_on_the_timeline_replaces_them_and_clears_only_beats(tmp_path):
    x, truth = drums(120, seconds=16, sr=48000)
    wav = write_wav(tmp_path / "musica.wav", stereo(x))
    app = create_app(Settings(token="t", data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        c.post("/api/projects", json={"name": "Ritmo"}, headers=H)
        (m,) = c.post("/api/project/media/import", json={"paths": [str(wav)]}, headers=H).json()["imported"]
        clip = c.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 2 * SEC}, headers=H).json()
        cid = clip["info"]["clip_id"]
        # El clip empieza a los 2 s del montaje y en el segundo 3 de la música.
        c.post("/api/project/edit", json={"op": "clip.trim", "clip_id": cid, "edge": "start", "time": 5 * SEC}, headers=H)
        c.post("/api/project/edit", json={"op": "clip.move", "clip_id": cid, "start": 2 * SEC}, headers=H)
        c.post("/api/project/edit", json={"op": "marker.add", "time": SEC // 2, "name": "Mío"}, headers=H)
        r = c.post("/api/audio/beats", json={"clip_id": cid}, headers=H)
        assert r.status_code == 200, r.text
        assert abs(r.json()["bpm"] - 120) < 2
        markers = [mk for mk in c.get("/api/project", headers=H).json()["document"]["timeline"]["markers"] if mk.get("name") == "Ritmo"]
        expected = [2 + (b - 3) for b in truth if 3 <= b < 16]  # en el montaje
        got = np.array([mk["time"] / SEC for mk in markers])
        assert len(got) >= 0.95 * len(expected)
        assert all(np.min(np.abs(got - e)) < 0.025 + 1 / 30 for e in expected)  # tolerancia: detección + un fotograma
        assert c.get("/api/project/history", headers=H).json()["history"][0]["label"].startswith("Marcar el ritmo")
        again = c.post("/api/audio/beats", json={"clip_id": cid, "every": 4}, headers=H).json()
        assert again["replaced"] == len(markers)  # repetir sustituye los del clip, no los duplica
        doc = c.get("/api/project", headers=H).json()["document"]
        assert len([mk for mk in doc["timeline"]["markers"] if mk.get("name") == "Ritmo"]) == again["markers"]
        assert abs(again["markers"] - len(markers) / 4) <= 1
        cleared = c.post("/api/audio/beats/clear", headers=H).json()
        assert cleared["removed"] == again["markers"]
        left = c.get("/api/project", headers=H).json()["document"]["timeline"]["markers"]
        assert [mk["name"] for mk in left] == ["Mío"]  # los marcadores propios se quedan
        bad = c.post("/api/audio/beats", json={"clip_id": cid, "every": 3}, headers=H)
        assert bad.status_code == 400 and bad.json()["code"] == "audio.bad_every"
