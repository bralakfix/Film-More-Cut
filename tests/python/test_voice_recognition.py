"""Reconocimiento de voces al separar hablantes: el usuario guarda la voz de cada persona (con su nombre) y, al separar
hablantes de OTRO audio con frases distintas, cada una se reconoce y recibe su nombre. Con el modelo real (CAM++) y
voces sintéticas de Windows; sin el modelo instalado se omiten las pruebas que lo usan."""

import subprocess

import numpy as np
import pytest
import tts
from test_phase9b_diarization import DAVID, SABINA, ZIRA, build_conversation, call, client, needs_model, wait  # noqa: F401

from vedit_ai.diarization import voices
from vedit_backend.voice_library import VoiceLibrary
from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg

OTHER_LINES = [
    (DAVID, "Today we are going to talk about editing video at home."),
    (ZIRA, "That sounds great, I have many questions about the timeline."),
    (SABINA, "Mañana grabamos la entrevista en el estudio a las nueve en punto."),
    (DAVID, "First you import the clips and then you cut the parts you do not need."),
    (SABINA, "Y al final se exporta el video con los subtítulos ya puestos."),
]


def _mp4(d, lines):
    audio, truth = build_conversation(d, lines)
    wav = tts._write_wav(d / f"conv-{len(lines)}.wav", audio, 16000)
    mp4 = d / f"conv-{len(lines)}.mp4"
    subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x202020:s=320x240:r=30",
         "-i", str(wav), "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(mp4)],
        check=True,
    )  # fmt: skip
    return mp4, truth


def _separate(client, path):  # noqa: F811
    media = call(client, "POST", "/api/project/media/import", json={"paths": [str(path)]})["imported"][0]["id"]
    done = wait(client, call(client, "POST", "/api/diarization", json={"media_id": media})["id"])
    assert done["status"] == "done", done
    return call(client, "GET", f"/api/diarization/{done['result']['diarization_id']}?full=true")


def _voice_of(analysis, t):
    """Hablante del análisis que habla en el instante `t` (segundos)."""
    turn = next(x for x in analysis["turns"] if x["start"] <= t <= x["end"])
    return next(s for s in analysis["speakers"] if s["id"] == turn["speaker"])


@needs_model
def test_saved_voices_are_recognized_by_name_in_another_recording(client, tmp_path):  # noqa: F811
    call(client, "POST", "/api/projects", json={"name": "Voces"})
    first, truth = _mp4(tmp_path, None or __import__("test_phase9b_diarization").LINES)
    a = _separate(client, first)
    assert all(not s.get("recognized") for s in a["speakers"])  # aún no hay voces guardadas
    names = {SABINA: "Sabina", DAVID: "David", ZIRA: "Zira"}
    for start, end, voice in truth:
        sp = _voice_of(a, (start + end) / 2)
        if sp["label"].startswith("Hablante"):
            call(
                client, "POST", f"/api/diarization/{a['id']}/rename", json={"speaker": sp["id"], "label": names[voice]}
            )
            sp["label"] = names[voice]
            r = client.post(
                f"/api/diarization/{a['id']}/voices", json={"speaker": sp["id"]}, headers={"X-Vedit-Token": "t"}
            )
            assert r.status_code == 200, r.text
    saved = call(client, "GET", "/api/voices")["voices"]
    assert sorted(v["name"] for v in saved) == ["David", "Sabina", "Zira"] and all("embedding" not in v for v in saved)

    second, truth2 = _mp4(tmp_path, OTHER_LINES)
    b = _separate(client, second)
    for start, end, voice in truth2:
        sp = _voice_of(b, (start + end) / 2)
        assert sp["label"] == names[voice], (voice, sp)
        assert sp["recognized"]["name"] == names[voice] and sp["recognized"]["score"] >= voices.MATCH_THRESHOLD
    summary = call(client, "GET", f"/api/diarization/{b['id']}")
    assert "prints" not in summary and all(s["has_print"] for s in summary["speakers"])


@needs_model
def test_a_speaker_without_a_name_or_a_print_cannot_be_saved(client, tmp_path):  # noqa: F811
    call(client, "POST", "/api/projects", json={"name": "Voces 2"})
    mp4, _ = _mp4(tmp_path, __import__("test_phase9b_diarization").LINES)
    a = _separate(client, mp4)
    r = client.post(f"/api/diarization/{a['id']}/voices", json={"speaker": 0}, headers={"X-Vedit-Token": "t"})
    assert r.status_code == 400 and r.json()["code"] == "voices.unnamed"


# ---- Sin el modelo: emparejamiento y biblioteca ------------------------------------------------------------------------------------


def _unit(seed, dim=192):
    v = np.random.default_rng(seed).normal(size=dim)
    return list(v / np.linalg.norm(v))


def _near(base, noise, seed):
    v = np.asarray(base) + noise * np.random.default_rng(seed).normal(size=len(base))
    return list(v / np.linalg.norm(v))


def test_matching_is_cautious_one_voice_per_speaker_and_only_when_clear():
    ana, luis = _unit(1), _unit(2)
    lib = [{"id": "a", "name": "Ana", "embedding": ana}, {"id": "l", "name": "Luis", "embedding": luis}]
    out = voices.match({0: _near(ana, 0.02, 3), 1: _near(luis, 0.02, 4), 2: _unit(9)}, lib)
    assert out[0]["name"] == "Ana" and out[1]["name"] == "Luis" and 2 not in out  # el desconocido no se nombra
    # Dos hablantes parecidos a Ana: solo el que más se parece se queda con su nombre.
    out = voices.match({0: _near(ana, 0.02, 5), 1: _near(ana, 0.05, 6)}, lib)
    assert list(out) == [0]
    # Ambiguo (casi igual de parecido a dos voces guardadas): sin nombre.
    mix = list(np.asarray(ana) + np.asarray(luis))
    assert voices.match({0: mix}, lib) == {}
    assert voices.match({}, lib) == {} and voices.match({0: ana}, []) == {}


def test_the_library_keeps_one_entry_per_name_and_refines_it(tmp_path):
    lib = VoiceLibrary(tmp_path / "voces")
    first = lib.save("Ana", _unit(1), {"media": "a.mp4"})
    again = lib.save(" ana ", _near(_unit(1), 0.1, 2), {"media": "b.mp4"})
    assert again["id"] == first["id"] and again["samples"] == 2 and len(lib.voices()) == 1
    assert abs(np.linalg.norm(lib.voices()[0]["embedding"]) - 1) < 1e-3
    lib.save("Luis", _unit(3), {})
    assert [v["name"] for v in lib.listing()] == ["Ana", "Luis"] and "embedding" not in lib.listing()[0]
    lib.delete(first["id"])
    assert [v["name"] for v in lib.listing()] == ["Luis"]
    with pytest.raises(VeditError):
        lib.delete("no-existe")
    with pytest.raises(VeditError):
        lib.save("  ", _unit(4), {})
    (tmp_path / "voces" / "voces.json").write_text("{dañado", encoding="utf-8")
    assert lib.listing() == []  # un archivo dañado no tumba la app


# ---- Guardar la voz con subtítulos elegidos por el usuario (2026-11-05) -------------------------------------------------


def _captions_from_truth(media_id, truth):
    """Un subtítulo por intervención, con sus tiempos reales (como si se hubiera transcrito)."""
    segments = []
    for i, (start, end, _voice) in enumerate(truth):
        a, b = int(start * 705_600_000), int(end * 705_600_000)
        segments.append(
            {"id": f"s{i}", "words": [{"id": f"w{i}", "text": f"frase {i}", "start": a, "end": b, "probability": 0.9}]}
        )
    return {"id": "set1", "media_id": media_id, "language": "es", "created_at": "2026-11-05T00:00:00+00:00", "source": {},
            "segments": segments}  # fmt: skip


@needs_model
def test_a_voice_saved_from_chosen_captions_is_recognized_in_another_recording(client, tmp_path):  # noqa: F811
    call(client, "POST", "/api/projects", json={"name": "Voces 3"})
    first, truth = _mp4(tmp_path, __import__("test_phase9b_diarization").LINES)
    media = call(client, "POST", "/api/project/media/import", json={"paths": [str(first)]})["imported"][0]["id"]
    call(client, "POST", "/api/project/edit", json={"op": "captions.set", "set": _captions_from_truth(media, truth)})
    names = {SABINA: "Sabina", DAVID: "David", ZIRA: "Zira"}
    for voice, name in names.items():
        chosen = [{"set_id": "set1", "segment_id": f"s{i}"} for i, (_a, _b, v) in enumerate(truth) if v == voice]
        saved = call(client, "POST", "/api/voices/from-captions", json={"name": name, "segments": chosen})
        assert saved["voice"]["name"] == name and saved["seconds"] >= voices.MIN_SAMPLE_S
        assert saved["voice"]["source"]["captions"] == len(chosen)
    assert sorted(v["name"] for v in call(client, "GET", "/api/voices")["voices"]) == ["David", "Sabina", "Zira"]

    # Otra conversación, con frases distintas: cada uno sale con su nombre.
    second, truth2 = _mp4(tmp_path, OTHER_LINES)
    b = _separate(client, second)
    for start, end, voice in truth2:
        assert _voice_of(b, (start + end) / 2)["label"] == names[voice], voice

    # Errores claros: sin subtítulos, con poca voz y con uno que no existe.
    def err(body):
        r = client.post("/api/voices/from-captions", json=body, headers={"X-Vedit-Token": "t"})
        return r.status_code, r.json().get("code")

    assert err({"name": "Ana", "segments": []}) == (400, "voices.no_samples")
    short = _captions_from_truth(media, [(0.0, 1.0, SABINA)])
    short["id"] = "set1"
    call(client, "POST", "/api/project/edit", json={"op": "captions.set", "set": short})
    assert err({"name": "Ana", "segments": [{"set_id": "set1", "segment_id": "s0"}]}) == (400, "voices.too_short")
    assert err({"name": "Ana", "segments": [{"set_id": "set1", "segment_id": "nada"}]}) == (
        400,
        "captions.unknown_segment",
    )
