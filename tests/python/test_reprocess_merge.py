"""Reprocesar un subtítulo (informe del usuario del 2026-11-05, con un video suyo de 30 min):

- «Los subtítulos a reprocesar ya no existen»: pedir dos veces el mismo tramo fallaba la segunda, porque la primera ya
  había sustituido esos subtítulos por otros nuevos;
- el hablante de las palabras se perdía al reprocesar;
- con el contexto de alrededor que ahora se transcribe, una palabra podía caer unos milisegundos dentro del subtítulo
  vecino y el proyecto la rechazaba («Las palabras de los subtítulos deben estar en orden temporal»).

Sin Whisper: la transcripción nueva se da hecha, como la devuelve el trabajador."""

import pytest

from vedit_backend.subtitles import SubtitleService, _fit_between
from vedit_core.errors import VeditError
from vedit_engine.captions.segment import MIN_WORD_FLICKS

F = 705_600_000


def _words(spec, speaker):
    return [
        {
            "id": f"{speaker}{i}{a}",
            "text": t,
            "start": int(a * F),
            "end": int(b * F),
            "probability": 0.9,
            "speaker": speaker,
        }
        for i, (t, a, b) in enumerate(spec)
    ]


def _doc():
    segments = [
        {"id": "s1", "words": _words([("Ya", 18.6, 19.0), ("no", 19.0, 20.4)], "Mariluz")},
        {"id": "s2", "words": _words([("Vate", 22.4, 22.9), ("amigo", 22.9, 23.7)], "Leonardo")},
        {"id": "s3", "words": _words([("Pues", 23.7, 24.0), ("vete", 24.0, 25.0)], "Mariluz")},
    ]
    cset = {"id": "set1", "media_id": "m1", "language": "es", "created_at": "", "source": {}, "segments": segments}
    return {"settings": {"width": 1920, "height": 1080}, "captions": [cset]}


def _result(words):
    return {
        "segments": [
            {"text": " ".join(w[0] for w in words), "avg_logprob": -0.2, "no_speech_prob": 0.01, "compression_ratio": 1.2,
             "words": [{"text": t, "start": a, "end": b, "probability": 0.9} for t, a, b in words]}
        ]
    }  # fmt: skip


def _merge(doc, segment_ids, words):
    svc = SubtitleService.__new__(SubtitleService)  # solo se usa la fusión, que no necesita el resto del servicio
    params = {"set_id": "set1", "replace_segments": segment_ids, "keep_window": [int(22.4 * F), int(23.7 * F)],
              "model_id": "whisper-large-v3-turbo"}  # fmt: skip
    return svc._merge_reprocessed(doc, params, _result(words))


def test_reprocessing_keeps_who_speaks_and_fits_between_the_neighbours():
    # «amigo» llega hasta 23,72 s: pisaría a «Pues» (23,7 s) del subtítulo siguiente.
    merged = _merge(_doc(), ["s2"], [("Vamos", 22.40, 22.95), ("amigo", 22.95, 23.72)])
    texts = [[w["text"] for w in s["words"]] for s in merged["segments"]]
    assert texts == [["Ya", "no"], ["Vamos", "amigo"], ["Pues", "vete"]]
    new = merged["segments"][1]["words"]
    assert {w["speaker"] for w in new} == {"Leonardo"}
    assert new[-1]["end"] == int(23.7 * F)  # recortada al empezar el siguiente
    ends = [w["end"] for s in merged["segments"] for w in s["words"]]
    starts = [w["start"] for s in merged["segments"] for w in s["words"]]
    assert all(b >= a for a, b in zip(ends, starts[1:], strict=False))  # orden temporal en todo el conjunto


def test_a_second_request_for_the_same_stretch_uses_what_is_there_now():
    doc = _doc()
    doc["captions"][0]["segments"][1]["id"] = "nuevo"  # el primer reproceso ya sustituyó «s2»
    merged = _merge(doc, ["s2"], [("Vamos", 22.40, 22.95), ("amigo", 22.95, 23.60)])
    assert [w["text"] for w in merged["segments"][1]["words"]] == ["Vamos", "amigo"]
    assert len(merged["segments"]) == 3


def test_nothing_heard_in_the_stretch_keeps_the_current_text():
    with pytest.raises(VeditError) as e:
        _merge(_doc(), ["s2"], [("lejos", 40.0, 40.5)])
    assert e.value.code == "asr.empty"


def test_fit_between_clips_overlaps_and_drops_words_that_do_not_fit():
    ws = [
        {"text": t, "start": int(a * F), "end": int(b * F)}
        for t, a, b in [("a", 0.9, 1.2), ("b", 1.1, 1.5), ("c", 1.95, 2.3)]
    ]
    out = _fit_between(ws, int(1.0 * F), int(2.0 * F))
    assert [(w["text"], w["start"] / F, w["end"] / F) for w in out] == [
        ("a", 1.0, 1.2),
        ("b", 1.2, 1.5),
        ("c", 1.95, 2.0),
    ]
    tiny = _fit_between([{"text": "x", "start": int(1.99 * F), "end": int(2.5 * F)}], 0, int(2.0 * F))
    assert tiny == [] or tiny[0]["end"] - tiny[0]["start"] >= MIN_WORD_FLICKS
