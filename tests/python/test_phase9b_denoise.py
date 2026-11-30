"""Fase 9b · reducción de ruido por modelo (DeepFilterNet3 REAL): audio, operación, exportación y API.

Voz sintética es-MX (texto conocido) con ruido blanco a relación señal/ruido conocida: se mide el suelo de ruido en los tramos
sin voz, cuánto se parece la voz a la limpia y que el audio siga sincronizado con la imagen.
Requiere DeepFilterNet3 instalado en models\\denoise y la voz «Microsoft Sabina»; si faltan, las pruebas se omiten."""

import subprocess
import time
from pathlib import Path

import numpy as np
import pytest
import tts
from fastapi.testclient import TestClient
from timeline_helpers import edit, make_doc

from vedit_ai import denoise
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import apply_edit

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "models" / "denoise" / "deepfilternet3-0.5.6" / "deep-filter-0.5.6-x86_64-pc-windows-msvc.exe"
pytestmark = pytest.mark.skipif(not EXE.is_file(), reason="DeepFilterNet3 no está instalado")
H_ = {TOKEN_HEADER: "t"}
RATE = 16000


def decode(path, start=0.0, dur=None):
    cmd = [
        str(ffmpeg.find_ffmpeg().ffmpeg),
        "-v",
        "error",
        "-ss",
        f"{start}",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(RATE),
    ]
    if dur:
        cmd += ["-t", f"{dur}"]
    raw = subprocess.run([*cmd, "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<i2").astype(float) / 32768


def db(x):
    return 20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-12)


def lag_ms(ref, x, max_ms=100):
    """Retardo de x respecto a ref (positivo = x llega tarde), por correlación cruzada."""
    n = min(len(ref), len(x), RATE * 10)
    m = RATE * max_ms // 1000
    best = max(
        range(-m, m + 1), key=lambda L: float(np.dot(ref[max(0, -L) : n - max(0, L)], x[max(0, L) : n - max(0, -L)]))
    )
    return best * 1000 / RATE


@pytest.fixture(scope="module")
def speech(tmp_path_factory):
    d = tmp_path_factory.mktemp("p9bdn")
    clean = tts.speak(tts.TEXT_ES, d / "clean.wav")
    noisy = tts.add_noise(clean, d / "noisy.wav", 5)  # ruido blanco a 5 dB de relación señal/ruido
    spans = tts.speech_spans(clean)
    x = decode(clean)
    voiced = np.zeros(len(x), bool)
    for a, b in spans:
        voiced[int(a * RATE) : int(b * RATE)] = True
    quiet = ~voiced
    quiet[: RATE // 10] = False
    return {"dir": d, "clean": clean, "noisy": noisy, "x_clean": x, "voiced": voiced, "quiet": quiet}


@pytest.fixture(scope="module")
def noisy_video(speech):
    d = speech["dir"]
    out = d / "noisy.mp4"
    subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x303030:s=320x240:r=30", "-i", str(speech["noisy"]),
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-ar", "48000", str(out)],
        check=True,
    )  # fmt: skip
    return out


@pytest.fixture(scope="module")
def cleaned(speech, tmp_path_factory):
    out = tmp_path_factory.mktemp("p9bdn_out") / "limpio.wav"
    info = denoise.denoise_media(EXE, speech["noisy"], out, 1)
    return out, info


# ---- El audio ------------------------------------------------------------------------------------------------------------------------


def test_the_noise_floor_falls_a_lot_and_the_voice_is_closer_to_the_clean_one(speech, cleaned):
    out, info = cleaned
    x, c, noisy = decode(out), speech["x_clean"], decode(speech["noisy"])
    n = min(len(x), len(c))
    q, v = speech["quiet"][:n], speech["voiced"][:n]
    floor_before, floor_after = db(noisy[:n][q]), db(x[:n][q])
    assert floor_before - floor_after > 18, (floor_before, floor_after)  # el suelo baja más de 18 dB
    ratio_before = db(c[:n][v]) - db(noisy[:n][v] - c[:n][v])
    ratio_after = db(c[:n][v]) - db(x[:n][v] - c[:n][v])
    assert ratio_after - ratio_before > 4, (ratio_before, ratio_after)  # y la voz queda más cerca de la limpia
    assert info["channels"] == 1 and info["atten_db"] == 100


def test_the_clean_audio_keeps_the_duration_the_rate_and_the_timing(speech, cleaned):
    out, _ = cleaned
    original = denoise.wav_seconds(speech["noisy"])
    assert abs(denoise.wav_seconds(out) - original) < 0.002  # la misma duración (a 48 kHz)
    x = decode(out)
    assert abs(lag_ms(speech["x_clean"], x)) <= 1.0  # `-D` compensa el retardo del modelo: sigue alineado


def test_a_limited_attenuation_leaves_more_noise_than_the_maximum(speech, tmp_path):
    soft = tmp_path / "suave.wav"
    denoise.denoise_media(EXE, speech["noisy"], soft, 1, 12)
    q = speech["quiet"]
    x, noisy = decode(soft), decode(speech["noisy"])
    n = min(len(x), len(q))
    drop = db(noisy[:n][q[:n]]) - db(x[:n][q[:n]])
    assert 6 < drop < 16, drop  # con límite de 12 dB el suelo baja unos 12 dB, no los ~25 del máximo


def test_bad_strength_and_a_missing_tool_are_refused(speech, tmp_path):
    for bad in (0, 5, 101):
        with pytest.raises(VeditError) as exc:
            denoise.denoise_media(EXE, speech["noisy"], tmp_path / "x.wav", 1, bad)
        assert exc.value.code == "denoise.bad_strength"
    with pytest.raises(VeditError) as exc:
        denoise.denoise_media(tmp_path / "no-existe.exe", speech["noisy"], tmp_path / "x.wav", 1)
    assert exc.value.code == "models.not_installed"
    with pytest.raises(VeditError) as exc:
        denoise.denoise_media(EXE, tmp_path / "no-existe.wav", tmp_path / "x.wav", 1)
    assert exc.value.code == "denoise.extract_failed"


# ---- La operación y el plan --------------------------------------------------------------------------------------------------------------


def derived_entry(doc, media_id, path, atten=100):
    from vedit_engine.media.probe import fingerprint, probe

    info = probe(path)
    return {
        "id": f"dn-{media_id}", "path": str(path), "kind": "audio", "fingerprint": fingerprint(path), "duration": info["duration"],
        "probe": info, "origin": "ai_generated", "denoised_from": media_id, "denoise": {"model": "deepfilternet3-0.5.6", "atten_db": atten},
    }  # fmt: skip


@pytest.fixture
def doc_with_clip(noisy_video):
    doc, ids = make_doc({"v.mp4": noisy_video}, ["v.mp4"])
    doc, info = edit(doc, op="clip.add", media_id=ids["v.mp4"], start=0)
    return doc, ids["v.mp4"], info["clip_id"]


def test_the_operation_adds_the_derived_medium_and_points_the_clip_at_it(doc_with_clip, cleaned):
    doc, media_id, clip_id = doc_with_clip
    entry = derived_entry(doc, media_id, cleaned[0])
    result = apply_edit(doc, {"op": "audio.denoise_model", "clip_ids": [clip_id], "derived": {media_id: entry}})
    assert result.patch[0] == {"op": "add", "path": "/media/-", "value": entry}
    from vedit_core.jsonpatch import apply_patch

    new, inverse = apply_patch(doc, result.patch)
    clip = next(c for t in new["timeline"]["tracks"] for c in t["clips"])
    assert clip["params"]["audio_from"] == entry["id"] and len(new["media"]) == 2
    back, _ = apply_patch(new, inverse)
    assert back == doc  # deshacer quita el medio y el parámetro


@pytest.mark.parametrize(
    "mutate",
    [
        lambda e, m: {**e, "kind": "video"},
        lambda e, m: {**e, "denoised_from": "otro"},
        lambda e, m: {**e, "path": ""},
        lambda e, m: {**e, "extra": 1},
    ],
)
def test_the_operation_refuses_malformed_derived_media(doc_with_clip, cleaned, mutate):
    doc, media_id, clip_id = doc_with_clip
    entry = mutate(derived_entry(doc, media_id, cleaned[0]), media_id)
    with pytest.raises(VeditError):
        apply_edit(doc, {"op": "audio.denoise_model", "clip_ids": [clip_id], "derived": {media_id: entry}})


def test_a_clip_cannot_point_at_the_clean_audio_of_another_medium(doc_with_clip, cleaned):
    doc, media_id, clip_id = doc_with_clip
    other = {**derived_entry(doc, media_id, cleaned[0]), "id": "ajeno", "denoised_from": "zzz"}
    doc2 = {**doc, "media": [*doc["media"], other]}
    with pytest.raises(VeditError) as exc:
        apply_edit(doc2, {"op": "clip.update", "clip_id": clip_id, "params": {"audio_from": "ajeno"}})
    assert exc.value.code in ("timeline.bad_audio_from", "bad_audio_from") or "audio limpio" in exc.value.user_message


def test_the_plan_reads_the_clean_file_with_the_same_clock(doc_with_clip, cleaned):
    doc, media_id, clip_id = doc_with_clip
    entry = derived_entry(doc, media_id, cleaned[0])
    result = apply_edit(doc, {"op": "audio.denoise_model", "clip_ids": [clip_id], "derived": {media_id: entry}})
    from vedit_core.jsonpatch import apply_patch

    new, _ = apply_patch(doc, result.patch)
    settings = ExportSettings(320, 240, None, "libx264", "low", "contain")
    plain, clean = build_plan(doc, settings), build_plan(new, settings)
    paths = lambda p: [part[part.index("-i") + 1] for part in p.inputs]  # noqa: E731
    assert paths(plain) == [doc["media"][0]["path"]]
    assert paths(clean) == [doc["media"][0]["path"], str(cleaned[0])]  # la imagen del original y el audio del limpio
    assert "[1:a:0]" in clean.filter_graph and "[0:a:0]" not in clean.filter_graph
    assert clean.inputs[1][:4] == plain.inputs[0][:4]  # mismo -ss y -t


def test_the_export_has_less_noise_and_stays_in_sync(doc_with_clip, cleaned, speech, tmp_path):
    doc, media_id, clip_id = doc_with_clip
    entry = derived_entry(doc, media_id, cleaned[0])
    result = apply_edit(doc, {"op": "audio.denoise_model", "clip_ids": [clip_id], "derived": {media_id: entry}})
    from vedit_core.jsonpatch import apply_patch

    new, _ = apply_patch(doc, result.patch)
    settings = ExportSettings(320, 240, None, "libx264", "low", "contain")
    plain = run_export(build_plan(doc, settings), tmp_path / "a", tmp_path / "t", "plain")["path"]
    clean = run_export(build_plan(new, settings), tmp_path / "b", tmp_path / "t", "clean")["path"]
    a, b = decode(plain), decode(clean)
    n = min(len(a), len(b), len(speech["quiet"]))
    q = speech["quiet"][:n]
    assert db(a[:n][q]) - db(b[:n][q]) > 15  # el suelo exportado baja más de 15 dB
    assert abs(lag_ms(a, b)) <= 2.0  # la exportación limpia sigue alineada con la original (y con la imagen)


# ---- Por la API ------------------------------------------------------------------------------------------------------------------------------


def call(client, method, path, **kw):
    r = client.request(method, path, headers=H_, **kw)
    assert r.status_code == 200, f"{method} {path}: {r.text}"
    return r.json()


def wait(client, job_id, timeout=300):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in call(client, "GET", "/api/jobs?all=true")["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.3)
    raise TimeoutError


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_app(Settings(token="t", data_dir=tmp_path, models_dir=ROOT / "models"), registry=CapabilityRegistry())
    ) as c:
        yield c


def test_the_api_cleans_a_clip_as_one_undoable_step_with_a_b_and_an_exportable_result(
    client, noisy_video, speech, tmp_path
):
    info = call(client, "GET", "/api/audio/denoise-model")
    assert info["installed"] and info["model_id"] == "deepfilternet3-0.5.6"
    call(client, "POST", "/api/projects", json={"name": "Limpiar"})
    imp = call(client, "POST", "/api/project/media/import", json={"paths": [str(noisy_video)]})
    media = imp["imported"][0]["id"]
    clip = call(client, "POST", "/api/project/edit", json={"op": "clip.add", "media_id": media, "start": 0})["info"][
        "clip_id"
    ]

    before = call(client, "GET", "/api/project/history")["history"]
    job = call(client, "POST", "/api/audio/denoise-model", json={"clip_ids": [clip], "strength_db": 100})
    done = wait(client, job["id"])
    assert done["status"] == "done" and done["result"]["applied"], done
    after = call(client, "GET", "/api/project/history")["history"]
    assert len(after) == len(before) + 1  # UNA operación
    doc = call(client, "GET", "/api/project")["document"]
    clip_doc = next(c for t in doc["timeline"]["tracks"] for c in t["clips"])
    derived = next(m for m in doc["media"] if m.get("denoised_from") == media)
    assert clip_doc["params"]["audio_from"] == derived["id"] and derived["origin"] == "ai_generated"
    assert Path(derived["path"]).is_file() and "denoised" in Path(derived["path"]).parts

    ab = call(client, "POST", "/api/audio/ab", json={"clip_id": clip, "start_s": 0.0, "duration_s": 6.0})
    assert (
        ab["stats"]["noise_floor_after_db"] < ab["stats"]["noise_floor_before_db"] - 10
    )  # A (original) contra B (limpio)

    again = wait(
        client, call(client, "POST", "/api/audio/denoise-model", json={"clip_ids": [clip], "strength_db": 100})["id"]
    )
    assert (
        again["status"] == "done" and again["result"]["applied"] is False
    )  # ya usa ese audio: no repite ni cambia nada
    assert again["result"]["timings"][0]["cached"] is True  # y el audio limpio se reutilizó, no se volvió a calcular
    assert len(call(client, "GET", "/api/project/history")["history"]) == len(after)

    call(client, "POST", "/api/project/undo")
    doc = call(client, "GET", "/api/project")["document"]
    assert not any(m.get("denoised_from") for m in doc["media"])
    assert "audio_from" not in (next(c for t in doc["timeline"]["tracks"] for c in t["clips"]).get("params") or {})
    call(client, "POST", "/api/project/redo")
    cleared = call(client, "POST", "/api/audio/denoise-model/clear", json={"clip_ids": [clip]})
    assert cleared["version"]
    doc = call(client, "GET", "/api/project")["document"]
    assert "audio_from" not in (next(c for t in doc["timeline"]["tracks"] for c in t["clips"]).get("params") or {})


def test_the_api_refuses_without_the_model_or_with_bad_input(tmp_path, noisy_video):
    with TestClient(
        create_app(Settings(token="t", data_dir=tmp_path, models_dir=tmp_path / "vacio"), registry=CapabilityRegistry())
    ) as c:
        assert call(c, "GET", "/api/audio/denoise-model")["installed"] is False
        call(c, "POST", "/api/projects", json={"name": "Sin modelo"})
        imp = call(c, "POST", "/api/project/media/import", json={"paths": [str(noisy_video)]})
        clip = call(
            c, "POST", "/api/project/edit", json={"op": "clip.add", "media_id": imp["imported"][0]["id"], "start": 0}
        )["info"]["clip_id"]
        for body, code in (
            ({"clip_ids": [clip]}, "models.not_installed"),
            ({"clip_ids": []}, "audio.nothing_selected"),
            ({"clip_ids": [clip], "strength_db": 3}, "denoise.bad_strength"),
        ):
            r = c.post("/api/audio/denoise-model", json=body, headers=H_)
            assert r.status_code in (400, 409) and r.json()["code"] == code, (body, r.text)


def test_removing_the_original_medium_removes_its_clean_audio(client, noisy_video):
    call(client, "POST", "/api/projects", json={"name": "Quitar"})
    media = call(client, "POST", "/api/project/media/import", json={"paths": [str(noisy_video)]})["imported"][0]["id"]
    clip = call(client, "POST", "/api/project/edit", json={"op": "clip.add", "media_id": media, "start": 0})["info"][
        "clip_id"
    ]
    assert (
        wait(client, call(client, "POST", "/api/audio/denoise-model", json={"clip_ids": [clip]})["id"])["status"]
        == "done"
    )
    derived = next(m for m in call(client, "GET", "/api/project")["document"]["media"] if m.get("denoised_from"))
    r = client.request("DELETE", f"/api/project/media/{derived['id']}", headers=H_)
    assert r.status_code == 400 and r.json()["code"] == "media.in_use"  # el limpio está en uso por el clip
    call(client, "POST", "/api/project/edit", json={"op": "clip.delete", "clip_ids": [clip]})
    call(client, "DELETE", f"/api/project/media/{media}")
    assert call(client, "GET", "/api/project")["document"]["media"] == []
