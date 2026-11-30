"""Etapa 2 del plan A–H · momentos destacados: tramos de análisis, duración 5 s–5 min, intervalos sin solapes, límite de
candidatos, edición de un momento sin regenerar, orden y guardado sin duplicados (docs/plan-modulos-A-H/ETAPA2-…).

Audio sintético con instantes «fuertes» conocidos: 4 s de voz simulada (ruido a −26 dBFS) y 1 s tranquilo, en bucle, y
ráfagas a +12 dB en los segundos de `LOUD`. Sin modelos: el modelo de lenguaje se simula."""

import json
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from vedit_ai import highlights
from vedit_ai.analysis import Transcript, Word, normalize_word
from vedit_ai.highlights import find
from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core import timebase as tb
from vedit_core.capabilities import CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg

F = tb.FLICKS_PER_SECOND
SR = find.SR
H = {TOKEN_HEADER: "t"}
LOUD = [60, 150, 260, 400, 520]  # inicio (s) de cada ráfaga fuerte de 6 s
TOTAL = 600.0


def synth(total: float = TOTAL, loud=LOUD, seed: int = 7, burst: float = 6.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(int(total * SR)) / SR
    gain = np.where(np.mod(t, 5.0) < 4.0, 0.05, 0.0005)  # 4 s de «voz» y 1 s tranquilo
    for a in loud:
        gain = np.where((t >= a) & (t < a + burst), gain * 4.0, gain)
    return (rng.normal(0, 1, len(t)) * gain).astype(np.float32)


@pytest.fixture(scope="module")
def audio():
    return synth()


def reader(samples):
    return lambda s, d: samples[int(s * SR) : int((s + d) * SR)]


def no_overlap(hs) -> bool:
    spans = sorted((h.start, h.end) for h in hs)
    return all(a_end <= b_start for (_a, a_end), (b_start, _b) in zip(spans, spans[1:], strict=False))


# ---- Tramos ---------------------------------------------------------------------------------------------------------
def test_ranges_are_validated_sorted_and_touching_ones_joined():
    assert find.normalize_ranges(None, 600) == [(0.0, 600.0)]
    assert find.normalize_ranges([(300, 400), (100, 200), (200, 250)], 600) == [(100.0, 250.0), (300.0, 400.0)]
    # en flicks (lo que usa la API) con las mismas reglas
    assert find.normalize_ranges([(10 * F, 40 * F)], 600 * F, per_second=F) == [(10.0 * F, 40.0 * F)]
    cases = [
        ([(100, 200), (150, 300)], "highlights.ranges_overlap", "El tramo 2 pisa el tramo 1"),
        ([(0, 4)], "highlights.range_too_short", "tramo 1"),
        ([(500, 700)], "highlights.bad_range", "tramo 1"),
        ([(50, 40)], "highlights.bad_range", None),
        ([(0, 10), (20, 29)], "highlights.too_short", "suman 19 s"),
        ([(i * 10, i * 10 + 6) for i in range(51)], "highlights.too_many_ranges", "50"),
    ]
    for ranges, code, text in cases:
        with pytest.raises(VeditError) as e:
            find.normalize_ranges(ranges, 600)
        assert e.value.code == code, ranges
        if text:
            assert text in e.value.user_message, e.value.user_message
    with pytest.raises(VeditError) as e:
        find.normalize_ranges(None, 19)
    assert e.value.code == "highlights.too_short"


def test_only_the_ranges_are_read_and_in_chunks_of_ten_minutes():
    calls = []

    def read(s, d):
        calls.append((s, d))
        return np.zeros(int(d * SR), dtype=np.float32)

    find.measure_levels(7200.0, [(100.0, 1500.0), (3000.0, 3030.0)], read)
    assert all(d <= find.CHUNK_S for _s, d in calls)
    covered = sorted(calls)
    assert covered[0][0] == 100 and sum(d for _s, d in calls) == 1400 + 30
    assert all(100 <= s and s + d <= 1500 or 3000 <= s and s + d <= 3030 for s, d in calls)


def test_smoothing_does_not_cross_the_gap_between_ranges():
    x = np.zeros(30)
    x[9] = 10.0  # pico al final del primer tramo
    out = find._smooth_in(x, [(0, 10), (12, 30)], 9)
    assert out[5:10].max() > 0 and np.all(out[12:] == 0)


def test_moments_stay_inside_their_ranges(audio):
    ranges = [(100.0, 200.0), (300.0, 420.0)]
    hs, notes = highlights.find_highlights(audio, None, TOTAL, top=5, length_s=20, ranges_s=ranges)
    assert hs, notes
    for h in hs:
        ri = h.range_index
        assert ranges[ri][0] - 1e-6 <= h.start / F and h.end / F <= ranges[ri][1] + 1e-6, (h.start / F, h.end / F)
    # las ráfagas dentro de los tramos (150 y 400 s) salen; las de fuera, nunca
    covered = [h for h in hs if h.start / F <= 152 and h.end / F >= 152]
    assert covered and any(h.start / F <= 402 and h.end / F >= 402 for h in hs)
    assert not any(h.start / F < 100 or h.end / F > 420 or 200 < h.start / F < 300 for h in hs)
    assert no_overlap(hs)


def test_a_range_shorter_than_the_length_gives_one_moment_that_fills_it(audio):
    hs, _notes = highlights.find_highlights(audio, None, TOTAL, top=3, length_s=60, ranges_s=[(140.0, 165.0)])
    assert len(hs) == 1
    assert (hs[0].start / F, hs[0].end / F) == (140.0, 165.0)
    assert any("ocupa entero" in n for n in hs[0].adjust)


# ---- Duración y solapes ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("length", [5.0, 30.0, 300.0])
def test_lengths_stay_in_their_margin(audio, length):
    lo, hi = find.length_bounds(length)
    hs, notes = highlights.find_highlights(audio, None, TOTAL, top=5, length_s=length)
    assert hs
    for h in hs:
        d = (h.end - h.start) / F
        # Con las fronteras entre vecinos fijadas antes de ajustar, en una búsqueda nueva no hay excepciones al margen.
        assert lo - 1e-3 <= d <= hi + 1e-3, (length, d, h.adjust)
        assert h.length_s == length
    assert no_overlap(hs)
    if length == 300:
        assert any("Solo caben 2 de los 5" in n for n in notes)


def test_many_long_moments_in_little_material_never_overlap(audio):
    hs, notes = highlights.find_highlights(audio, None, TOTAL, top=80, length_s=60)
    assert 0 < len(hs) <= 10
    assert no_overlap(hs)
    assert any("Solo caben 10 de los 80" in n for n in notes)


@pytest.mark.parametrize("with_sentences", [False, True])
def test_dense_short_moments_are_not_dropped(with_sentences):
    """Regresión de la medición real (etapa 2): con L = 5 s y 80 pedidos, recortar DESPUÉS de ajustar descartaba
    16 de 71 (55 momentos). Peor caso: 80 centros separados exactamente 5 s, con segundos tranquilos y finales de frase
    JUNTO a cada centro (lo normal tras una exclamación). Con el método anterior (ajustar cada uno y recortar después)
    estos datos dan descartes; con las fronteras fijadas antes, ninguno se pisa, todos duran 5–6,25 s y la red de
    seguridad (`resolve_overlaps`) no descarta ninguno."""
    centers = [10.0 + 5.0 * k for k in range(80)]
    rms = np.full(420, -20.0)
    for k in range(80):
        rms[int(10.0 + 5.0 * k)] = -50.0  # el segundo más tranquilo, justo tras cada centro
    signals = find.Signals(rms, np.ones(420, dtype=bool), -40.0)
    ends = [10.6 + 5.0 * k for k in range(80)] if with_sentences else []
    starts = [10.7 + 5.0 * k for k in range(80)] if with_sentences else []
    # El método anterior, con estos mismos datos, descartaba (prueba de que esto es una regresión de verdad).
    quiet = signals.quiet_points()
    old = [find.Span(*find.fit_window(c, 5.0, 0.0, 420.0, starts, ends, quiet)[:2], c, 0.5) for c in centers]
    assert find.resolve_overlaps(old, ends, signals)[1], "el caso ya no reproduce el fallo anterior"
    fitted = find.fit_many([(c, 0.0, 420.0) for c in centers], 5.0, starts, ends, signals)
    spans = [find.Span(lo, hi, c, 0.5) for c, (lo, hi, _n) in zip(centers, fitted, strict=True)]
    kept, dropped = find.resolve_overlaps(spans, ends, signals)
    assert not dropped and len(kept) == 80
    for s in kept:
        assert 5 - 1e-6 <= s.hi - s.lo <= 6.25 + 1e-6, (s.lo, s.hi)
    ordered = sorted(kept, key=lambda s: s.lo)
    assert all(a.hi <= b.lo + 1e-9 for a, b in zip(ordered, ordered[1:], strict=False))


def test_neighbour_limits_say_so_and_do_not_claim_a_short_range():
    signals = find.Signals(None, None, -90.0)
    fitted = find.fit_many([(100.0, 0.0, 600.0), (106.0, 0.0, 600.0)], 5.0, [], [], signals)
    (a_lo, a_hi, a_notes), (b_lo, b_hi, b_notes) = fitted
    assert a_hi <= b_lo and a_hi - a_lo >= 5 - 1e-6 and b_hi - b_lo >= 5 - 1e-6
    for notes in (a_notes, b_notes):
        assert not any("ocupa entero" in n for n in notes)
    assert find.space_out([(100.0, 0.5, "a"), (103.0, 0.9, "b"), (200.0, 0.1, "c")], 5.0) == (["b", "c"], ["a"])


def test_bad_top_and_length_are_refused(audio):
    for kwargs, code in (
        ({"top": 0}, "highlights.bad_top"),
        ({"top": 81}, "highlights.bad_top"),
        ({"length_s": 4}, "highlights.bad_length"),
        ({"length_s": 301}, "highlights.bad_length"),
    ):
        with pytest.raises(VeditError) as e:
            highlights.find_highlights(audio, None, TOTAL, **kwargs)
        assert e.value.code == code
    assert highlights.find_highlights(audio, None, TOTAL, top=80)[0] is not None  # 80 sí vale


def test_overlaps_are_cut_at_the_quietest_second_and_tiny_leftovers_dropped():
    rms = np.full(100, -20.0)
    rms[47] = -60.0  # el segundo más tranquilo de la zona compartida
    signals = find.Signals(rms, np.ones(100, dtype=bool), -30.0)
    a, b = find.Span(20.0, 55.0, 35.0, 0.9), find.Span(40.0, 75.0, 60.0, 0.5)
    kept, dropped = find.resolve_overlaps([a, b], [], signals)
    assert not dropped and a.hi == b.lo == 47.5
    # con un fin de frase dentro de la zona, se prefiere
    a, b = find.Span(20.0, 55.0, 35.0, 0.9), find.Span(40.0, 75.0, 60.0, 0.5)
    find.resolve_overlaps([a, b], [44.0], signals)
    assert a.hi == b.lo == 44.0
    # si el corte deja menos de 5 s, sale el de menor puntuación
    a, b = find.Span(20.0, 60.0, 40.0, 0.4), find.Span(41.0, 46.0, 43.0, 0.8)  # corte en 42 → b queda en 4 s
    kept, dropped = find.resolve_overlaps([a, b], [], find.Signals(None, None, -90.0))
    assert dropped == [a] and kept == [b]


def test_window_snaps_to_sentence_ends_within_tolerance():
    lo, hi, notes = find.fit_window(100.0, 30.0, 0.0, 600.0, starts=[83.0, 120.0], ends=[118.0, 140.0], quiet=[])
    assert (lo, hi) == (83.0, 118.0) and not notes  # bordes a ±7,5 s como mucho (25 % de 30 s)
    lo, hi, _ = find.fit_window(100.0, 30.0, 0.0, 600.0, starts=[60.0], ends=[160.0], quiet=[])
    assert (lo, hi) == (85.0, 115.0)  # fuera de la tolerancia: no se mueven


# ---- Modelo de lenguaje (simulado) --------------------------------------------------------------------------------
def words_every(total: float, step: float = 0.5) -> list[Word]:
    out = []
    t = 0.0
    while t < total:
        if (t % 5.0) < 4.0:
            text = "¡increíble!" if any(a <= t < a + 6 for a in LOUD) else "palabra"
            i = len(out)
            out.append(Word(i, f"w{i}", text, int(t * F), int((t + step * 0.8) * F), normalize_word(text)))
        t += step
    return out


class FakeLLM:
    def __init__(self):
        self.texts: list[str] = []

    def chat_json(self, _system, numbered, _schema, name=None, max_tokens=None):
        lines = numbered.split("\n")
        self.texts += lines
        return {"scores": [{"i": i, "score": 3} for i in range(len(lines))]}


def test_with_the_language_model_at_most_120_candidates_are_rated(audio):
    tr = Transcript("m", int(TOTAL * F), words_every(TOTAL))
    llm = FakeLLM()
    result = find.analyze(tr, TOTAL, reader(audio), top=80, length_s=5, provider=llm)
    assert 0 < len(llm.texts) <= find.LLM_MAX_CANDIDATES
    assert any("como mucho 120 candidatos" in n for n in result.notes)
    assert no_overlap(result.highlights)


def test_long_texts_reach_the_model_as_start_middle_and_end():
    text = " ".join(f"p{i:04d}" for i in range(600))  # ~3000 caracteres
    out = find.llm_text(text)
    assert len(out) <= find.LLM_TEXT_CHARS
    assert out.startswith("p0000") and out.endswith("p0599") and ("p0300" in out or "p0299" in out)
    assert out.count(" … ") == 2
    assert find.llm_text("corto") == "corto"


# ---- Por la API (FFmpeg real) ---------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def clip_mp4(tmp_path_factory):
    d = tmp_path_factory.mktemp("hl2")
    wav = d / "voz.wav"
    import wave

    x = (np.clip(synth(240.0, loud=[40, 100, 130, 200]), -1, 1) * 32767).astype("<i2")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(x.tobytes())
    out = d / "voz.mp4"
    subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x202020:s=160x120:r=10:d=240",
         "-i", str(wav), "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)],
        check=True,
    )  # fmt: skip
    return out


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(token="t", data_dir=tmp_path, models_dir=tmp_path / "models"), registry=CapabilityRegistry())


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def call(client, method, path, status=200, **kw):
    r = client.request(method, path, headers=H, **kw)
    assert r.status_code == status, f"{method} {path}: {r.text}"
    return r.json()


def wait(client, job_id, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = next(j for j in call(client, "GET", "/api/jobs?all=true")["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.2)
    raise TimeoutError


@pytest.fixture
def project(client, clip_mp4):
    call(client, "POST", "/api/projects", json={"name": "Destacados 2"})
    mid = call(client, "POST", "/api/project/media/import", json={"paths": [str(clip_mp4)]})["imported"][0]["id"]
    return mid


def search(client, mid, **body):
    job = call(client, "POST", "/api/highlights", json={"media_id": mid, **body})
    done = wait(client, job["id"])
    assert done["status"] == "done", done
    hid = done["result"]["highlights_id"]
    return next(s for s in call(client, "GET", f"/api/highlights?media_id={mid}")["searches"] if s["id"] == hid)


def spans_ok(items) -> bool:
    s = sorted((h["start"], h["end"]) for h in items)
    return all(a_end <= b_start for (_a, a_end), (b_start, _b) in zip(s, s[1:], strict=False))


def test_api_validates_and_keeps_the_default_length(client, project):
    mid = project
    for body, code in (
        ({"top": 81}, "highlights.bad_top"),
        ({"length_s": 301}, "highlights.bad_length"),
        ({"ranges": [{"start": 10 * F, "end": 60 * F}, {"start": 50 * F, "end": 90 * F}]}, "highlights.ranges_overlap"),
        ({"ranges": [{"start": 10 * F, "end": 12 * F}]}, "highlights.range_too_short"),
        ({"ranges": [{"start": 200 * F, "end": 400 * F}]}, "highlights.bad_range"),
    ):
        assert call(client, "POST", "/api/highlights", status=400, json={"media_id": mid, **body})["code"] == code
    settings = call(client, "GET", "/api/highlights/settings")
    assert settings["default_length_s"] == 30 and settings["max_top"] == 80
    assert call(client, "PUT", "/api/highlights/settings", status=400, json={"default_length_s": 4})["code"] == "highlights.bad_length"
    assert call(client, "PUT", "/api/highlights/settings", json={"default_length_s": 12})["default_length_s"] == 12
    job = call(client, "POST", "/api/highlights", json={"media_id": mid, "top": 2})
    assert job["params"]["length_s"] == 12 and job["params"]["ranges"] is None
    wait(client, job["id"])


def test_api_says_when_the_language_model_was_asked_for_but_not_ready(client, project):
    """En `tmp_path` no hay modelo de lenguaje: la petición se ignora y la búsqueda lo dice en sus notas."""
    job = call(client, "POST", "/api/highlights", json={"media_id": project, "top": 2, "use_llm": True})
    assert job["params"]["use_llm"] is False and job["params"]["llm_requested"] is True
    assert wait(client, job["id"])["status"] == "done"
    s = call(client, "GET", f"/api/highlights?media_id={project}")["searches"][0]
    assert any("no estaba listo" in n for n in s["notes"])


def test_api_ranges_edit_order_and_save(client, project):
    mid = project
    ranges = [{"start": 20 * F, "end": 70 * F}, {"start": 90 * F, "end": 150 * F}, {"start": 150 * F, "end": 160 * F}]
    s = search(client, mid, top=6, length_s=10, ranges=ranges)
    assert s["ranges"] == [[20 * F, 70 * F], [90 * F, 160 * F]]  # contiguos unidos, y se ve
    items = s["highlights"]
    assert items and spans_ok(items)
    assert [h["start"] for h in items] == sorted(h["start"] for h in items)  # cronológico por defecto
    for h in items:
        assert 20 * F <= h["start"] and h["end"] <= 160 * F and not (70 * F < h["start"] < 90 * F)
        assert {"id", "center", "length_s"} <= h.keys()
    assert "signals" not in s  # la lista no carga las señales por segundo

    hid = s["id"]
    first, rest = items[0], items[1:]
    # Nueva duración para UNO: los demás no cambian.
    after = call(client, "PATCH", f"/api/highlights/{hid}/items/{first['id']}", json={"length_s": 5})["highlights"]
    changed = next(h for h in after if h["id"] == first["id"])
    assert 5 * F - F // 100 <= changed["end"] - changed["start"] <= 6.25 * F + F // 100 and changed["length_s"] == 5
    assert [h for h in after if h["id"] != first["id"]] == rest
    # Inicio y fin a mano que pisan a otro → rechazo; dentro de un hueco → vale.
    if rest:
        other = rest[0]
        r = call(client, "PATCH", f"/api/highlights/{hid}/items/{first['id']}", status=400,
                 json={"start": other["start"] - 2 * F, "end": other["start"] + 3 * F})  # fmt: skip
        assert r["code"] in ("highlights.overlap", "highlights.bad_length")
    r = call(client, "PATCH", f"/api/highlights/{hid}/items/{first['id']}", status=400, json={"start": 0, "end": 2 * F})
    assert r["code"] == "highlights.bad_length"
    call(client, "PATCH", f"/api/highlights/{hid}/items/{first['id']}", json={"name": "  El mejor  "})
    # Orden manual: al revés.
    ids = [h["id"] for h in after]
    assert call(client, "PATCH", f"/api/highlights/{hid}", status=400, json={"order": ids[:-1]})["code"] == "highlights.bad_order"
    shown = call(client, "PATCH", f"/api/highlights/{hid}", json={"order": ids[::-1]})["highlights"]
    assert [h["id"] for h in shown] == ids[::-1]
    # Guardar en el orden mostrado y sin duplicados.
    saved = call(client, "POST", f"/api/highlights/{hid}/save", json={})
    secs = call(client, "GET", f"/api/media/{mid}/sections")["sections"]
    by_id = {sec["id"]: sec for sec in secs}
    names = [by_id[i]["name"] for i in saved["info"]["section_ids"]]
    assert names[: len(ids) - 1] == [f"Destacado {n + 1}" for n in range(len(ids) - 1)] and "El mejor" in names
    assert call(client, "POST", f"/api/highlights/{hid}/save", status=400, json={})["code"] == "highlights.already_saved"
    call(client, "POST", "/api/project/undo")  # sin sus secciones, se pueden guardar otra vez
    assert len(call(client, "POST", f"/api/highlights/{hid}/save", json={"ids": [ids[0]]})["info"]["section_ids"]) == 1
    # Quitar un momento.
    left = call(client, "DELETE", f"/api/highlights/{hid}/items/{ids[0]}")["highlights"]
    assert ids[0] not in [h["id"] for h in left]
    assert call(client, "DELETE", f"/api/highlights/{hid}/items/{ids[0]}", status=400)["code"] == "highlights.unknown_item"
    # Nueva duración para TODOS, sin volver a analizar: sin solapes y dentro de los tramos.
    all_long = call(client, "PATCH", f"/api/highlights/{hid}", json={"length_s": 40})
    assert all_long["length_s"] == 40 and spans_ok(all_long["highlights"])
    for h in all_long["highlights"]:
        assert 20 * F <= h["start"] and h["end"] <= 160 * F


def test_api_length_change_is_trimmed_at_the_neighbour_or_refused(client, project):
    s = search(client, project, top=8, length_s=15)
    items = sorted(s["highlights"], key=lambda h: h["start"])
    assert len(items) >= 2
    a, b = items[0], items[1]
    res = call(client, "PATCH", f"/api/highlights/{s['id']}/items/{a['id']}", json={"length_s": 300})
    new_a = next(h for h in res["highlights"] if h["id"] == a["id"])
    new_b = next(h for h in res["highlights"] if h["id"] == b["id"])
    assert new_b == b, "el vecino no cambia"
    assert new_a["end"] <= b["start"] and spans_ok(res["highlights"])
    assert any("para no pisarlo" in n for n in new_a["adjust"])


def test_api_relength_all_from_5_to_60_respaces_and_says_how_many_went(client, project):
    s = search(client, project, top=40, length_s=5)
    before = len(s["highlights"])
    assert before > 4
    res = call(client, "PATCH", f"/api/highlights/{s['id']}", json={"length_s": 60})
    items = res["highlights"]
    assert 0 < len(items) <= 4 and spans_ok(items)  # 240 s ÷ 60 s
    lo, hi = 45 * F, 75 * F
    for h in items:
        assert h["length_s"] == 60 and (lo - F // 100 <= h["end"] - h["start"] <= hi + F // 100 or h["start"] == 0 or h["end"] >= 239 * F)
    assert any(f"se descartaron {before - len(items)} momentos" in n for n in res["notes"])


def test_old_searches_are_still_read_edited_and_saved(client, project, app):
    mid = project
    folder = Path(app.state.workspace.project.path).parent / "highlights"
    folder.mkdir(exist_ok=True)
    old = {
        "id": "antigua1", "media_id": mid, "created_at": "2026-11-01T00:00:00+00:00", "seconds": 1.0,
        "with_transcript": False, "notes": [],
        "highlights": [
            {"start": 100 * F, "end": 130 * F, "score": 0.9, "excitement": 0.9, "content": 0.0, "text": "", "reasons": ["x"]},
            {"start": 30 * F, "end": 60 * F, "score": 0.5, "excitement": 0.5, "content": 0.0, "text": "", "reasons": ["y"]},
        ],
    }  # fmt: skip
    (folder / "antigua1.json").write_text(json.dumps(old), encoding="utf-8")
    s = next(x for x in call(client, "GET", f"/api/highlights?media_id={mid}")["searches"] if x["id"] == "antigua1")
    assert [h["id"] for h in s["highlights"]] == ["h1", "h0"]  # ids de su posición original; orden cronológico
    assert s["highlights"][0]["center"] == 45 * F and s["highlights"][0]["length_s"] == 30
    res = call(client, "PATCH", "/api/highlights/antigua1/items/h1", json={"length_s": 10})
    h1 = next(h for h in res["highlights"] if h["id"] == "h1")
    assert 7.5 * F <= h1["end"] - h1["start"] <= 12.5 * F
    assert call(client, "POST", "/api/highlights/antigua1/save", json={"indexes": [0]})["info"]["section_ids"]


@contextmanager
def queue_full(app, resource="cpu_heavy"):
    q = app.state.workspace.queue
    with q._cv:
        saved = q._in_use[resource]
        q._in_use[resource] = q._capacity[resource]
    try:
        yield
    finally:
        with q._cv:
            q._in_use[resource] = saved
            q._cv.notify_all()


def test_retry_keeps_length_and_ranges(client, project, app):
    body = {"media_id": project, "top": 3, "length_s": 8, "ranges": [{"start": 30 * F, "end": 90 * F}]}
    with queue_full(app):
        job = call(client, "POST", "/api/highlights", json=body)
        call(client, "POST", f"/api/jobs/{job['id']}/cancel")
    new = call(client, "POST", f"/api/jobs/{job['id']}/retry")
    assert new["params"]["length_s"] == 8 and new["params"]["ranges"] == [[30 * F, 90 * F]]
    assert wait(client, new["id"])["status"] == "done"
    # Una tarea guardada antes de la etapa 2 (sin duración ni tramos) se reintenta con los valores por defecto.
    assert app.state.workspace.sections.start_highlights(project, 2)["params"]["length_s"] == 30
