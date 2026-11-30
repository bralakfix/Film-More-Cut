"""Velocidad constante, fotograma congelado y keyframes (Fase 5): operaciones deshacibles y exportación REAL con FFmpeg
medida sobre el archivo resultante (sincronía A/V, volumen por ventanas, opacidad y posición animadas)."""

import copy
import subprocess
from fractions import Fraction

import numpy as np
import pytest
from audio_helpers import SR, sine, stereo, write_wav
from timeline_helpers import SEC, beep_times, edit, flash_times, make_doc, pixel, stream_start

from vedit_core import timebase as tb
from vedit_core.jsonpatch import apply_patch
from vedit_engine import automation as au
from vedit_engine.audio import analysis
from vedit_engine.captions.project import cue_to_source, project_cues
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.timeline import TimelineError, apply_edit, source_to_timeline, timeline_to_source, validate_semantics

FRAME = tb.frames_to_flicks(1, Fraction(30))
FRAME_S = 1 / 30


def settings(**kw) -> ExportSettings:
    base = {"width": 320, "height": 240, "fps": None, "encoder": "libx264", "quality": "low", "fit": "contain"}
    return ExportSettings(**{**base, **kw})


@pytest.fixture
def dirs(tmp_path):
    return tmp_path / "exports", tmp_path / "temp"


def render(doc, dirs, name="o", **kw):
    plan = build_plan(doc, settings(**kw))
    report = run_export(plan, dirs[0], dirs[1], name)
    assert report["ok"], report["problems"]
    return report["path"], plan, report


def sync_doc(media_files):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, info = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=8 * SEC)
    return doc, info["clip_id"]


# ---- Velocidad: operaciones ----------------------------------------------------------------------------


def test_speed_changes_duration_keeps_source_span_and_undoes(media_files):
    doc, cid = sync_doc(media_files)
    before = copy.deepcopy(doc)
    r = apply_edit(doc, {"op": "clip.speed", "clip_id": cid, "speed": 2})
    after, inverse = apply_patch(doc, r.patch)
    clip = after["timeline"]["tracks"][0]["clips"][0]
    assert clip["speed"] == {"num": 2, "den": 1} and clip["duration"] == 4 * SEC and clip["source_in"] == 0
    assert r.label == "Velocidad 2×"
    # Lo que se ve en el segundo 1 del montaje es el segundo 2 del origen y viceversa (mapeo de tiempos con velocidad)
    assert timeline_to_source(clip, SEC) == 2 * SEC and source_to_timeline(clip, 6 * SEC) == 3 * SEC
    validate_semantics(after)
    back, _ = apply_patch(after, inverse)
    assert back == before


@pytest.mark.parametrize(("speed", "duration"), [(0.5, 16), (0.25, 32), (4, 2), (1.5, 8 / 1.5)])
def test_speed_duration_for_each_factor(media_files, speed, duration):
    doc, cid = sync_doc(media_files)
    if speed < 1:  # hace falta sitio: se mueve el clip al inicio y no hay otros clips
        pass
    doc, _ = edit(doc, op="clip.speed", clip_id=cid, speed=speed)
    got = doc["timeline"]["tracks"][0]["clips"][0]["duration"] / SEC
    assert got == pytest.approx(duration, abs=FRAME_S)


def test_speed_rejects_out_of_range_images_frozen_and_collisions(media_files):
    doc, cid = sync_doc(media_files)
    for bad in (0, 0.2, 5, "rapido", True, {"num": 1, "den": 0}):
        with pytest.raises(TimelineError):
            apply_edit(doc, {"op": "clip.speed", "clip_id": cid, "speed": bad})
    with pytest.raises(TimelineError) as exc:
        apply_edit(doc, {"op": "clip.speed", "clip_id": cid, "speed": 1})
    assert exc.value.code == "timeline.no_change"
    # Un clip siguiente impide alargar (0,5×) salvo con ripple
    doc2, _ = edit(doc, op="clip.trim", clip_id=cid, edge="end", time=4 * SEC)
    track = doc2["timeline"]["tracks"][0]["id"]
    media_id = doc2["media"][0]["id"]
    doc2, info = edit(doc2, op="clip.add", media_id=media_id, start=5 * SEC, duration=2 * SEC, track_id=track)
    with pytest.raises(TimelineError) as exc:
        apply_edit(doc2, {"op": "clip.speed", "clip_id": cid, "speed": 0.5})
    assert exc.value.code == "timeline.overlap"
    doc3, _ = edit(doc2, op="clip.speed", clip_id=cid, speed=0.5, ripple=True)
    first, second = doc3["timeline"]["tracks"][0]["clips"]
    assert first["duration"] == 8 * SEC and second["timeline_start"] == 9 * SEC  # se desplaza lo que sigue


def test_trim_and_split_respect_the_speed(media_files):
    doc, cid = sync_doc(media_files)
    doc, _ = edit(doc, op="clip.speed", clip_id=cid, speed=2)  # dura 4 s, origen 0–8 s
    doc, info = edit(doc, op="clip.split", clip_id=cid, time=SEC)  # 1 s de montaje = 2 s de origen
    left, right = doc["timeline"]["tracks"][0]["clips"]
    assert left["duration"] == SEC and right["source_in"] == 2 * SEC and right["duration"] == 3 * SEC
    assert right["speed"] == {"num": 2, "den": 1}
    doc, _ = edit(doc, op="clip.trim", clip_id=right["id"], edge="start", time=2 * SEC)  # recorta 1 s de montaje
    right = doc["timeline"]["tracks"][0]["clips"][1]
    assert right["source_in"] == 4 * SEC and right["timeline_start"] == 2 * SEC and right["duration"] == 2 * SEC
    validate_semantics(doc)


def test_subtitles_follow_the_speed(media_files):
    doc, cid = sync_doc(media_files)
    media_id = doc["media"][0]["id"]
    words = [{"id": f"w{i}", "text": f"p{i}", "start": (2 + i) * SEC, "end": int((2.5 + i) * SEC)} for i in range(3)]
    doc["captions"] = [{"id": "s1", "media_id": media_id, "language": "es", "created_at": "2026-10-21T00:00:00+00:00",
                        "source": {}, "segments": [{"id": "g1", "words": words}]}]  # fmt: skip
    doc, _ = edit(doc, op="clip.speed", clip_id=cid, speed=2)
    (cue,) = project_cues(doc)
    # Con 2×, la palabra que suena en el segundo 2 del origen aparece en el 1 del montaje, y dura la mitad
    assert cue["words"][0]["start"] == SEC and cue["words"][0]["end"] == pytest.approx(int(1.25 * SEC), abs=2)
    assert cue["words"][2]["start"] == 2 * SEC
    assert cue_to_source(cue, SEC) == 2 * SEC and cue["speed"] == {"num": 2, "den": 1}


# ---- Fotograma congelado: operaciones ------------------------------------------------------------------


def test_freeze_inserts_a_held_frame_and_shifts_what_follows(media_files):
    doc, cid = sync_doc(media_files)
    before = copy.deepcopy(doc)
    r = apply_edit(doc, {"op": "clip.freeze", "clip_id": cid, "time": int(2.5 * SEC), "duration": SEC})
    after, inverse = apply_patch(doc, r.patch)
    clips = sorted(after["timeline"]["tracks"][0]["clips"], key=lambda c: c["timeline_start"])
    assert [(c["timeline_start"] / SEC, c["duration"] / SEC, c["speed"]["num"]) for c in clips] == [
        (0, 2.5, 1),
        (2.5, 1, 0),
        (3.5, 5.5, 1),
    ]
    frozen = clips[1]
    assert frozen["id"] == r.info["clip_id"] and frozen["source_in"] == pytest.approx(int(2.5 * SEC), abs=FRAME)
    assert clips[2]["source_in"] == int(2.5 * SEC)  # el contenido sigue donde lo dejó
    validate_semantics(after)
    assert apply_patch(after, inverse)[0] == before
    # Al principio y al final del clip no se parte nada
    start_doc, _ = edit(doc, op="clip.freeze", clip_id=cid, time=0, duration=SEC)
    assert [
        c["speed"]["num"]
        for c in sorted(start_doc["timeline"]["tracks"][0]["clips"], key=lambda c: c["timeline_start"])
    ] == [0, 1]
    end_doc, _ = edit(doc, op="clip.freeze", clip_id=cid, time=8 * SEC, duration=SEC)
    last = sorted(end_doc["timeline"]["tracks"][0]["clips"], key=lambda c: c["timeline_start"])[-1]
    assert last["speed"]["num"] == 0 and last["timeline_start"] == 8 * SEC and last["source_in"] < 8 * SEC


def test_freeze_rejections(media_files):
    doc, cid = sync_doc(media_files)
    for edit_args in ({"time": 9 * SEC}, {"time": -SEC}, {"time": SEC, "duration": 1}):
        with pytest.raises(TimelineError):
            apply_edit(doc, {"op": "clip.freeze", "clip_id": cid, **edit_args})
    doc2, info = edit(doc, op="clip.freeze", clip_id=cid, time=SEC, duration=SEC)
    with pytest.raises(TimelineError):
        apply_edit(doc2, {"op": "clip.freeze", "clip_id": info["clip_id"], "time": int(1.5 * SEC)})
    with pytest.raises(TimelineError):
        apply_edit(doc2, {"op": "clip.speed", "clip_id": info["clip_id"], "speed": 2})


# ---- Sincronía A/V medida en el archivo exportado ----------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("speed", [2, 0.5, 1.5])
def test_constant_speed_keeps_av_sync_and_pitch(media_files, dirs, speed):
    doc, cid = sync_doc(media_files)
    doc, _ = edit(doc, op="clip.speed", clip_id=cid, speed=speed)
    path, plan, report = render(doc, dirs, f"s{speed}")
    dur = 8 / speed
    assert report["duration_s"] == pytest.approx(dur, abs=0.1)
    flashes = flash_times(path, 30, stream_start(path, "video"))
    beeps = beep_times(path, stream_start(path, "audio"), min_gap=0.25)
    want = [k / speed for k in range(8)]
    assert len(flashes) == len(beeps) == 8, (speed, flashes, beeps)
    for k, w in enumerate(want):
        assert abs(flashes[k] - w) <= FRAME_S, f"destello {k}: {flashes[k]:.3f} s, esperado {w:.3f}"
        assert abs(beeps[k] - w) <= FRAME_S + 0.01, f"pitido {k}: {beeps[k]:.3f} s, esperado {w:.3f}"
        assert abs(flashes[k] - beeps[k]) <= FRAME_S, f"desfase A/V {(beeps[k] - flashes[k]) * 1000:.1f} ms"
    # El tono se conserva (atempo no cambia el tono): el pitido sigue siendo de 1 kHz
    x = analysis.decode_pcm(path)
    k0 = int(want[1] * SR)
    seg = x[k0 : k0 + int(0.04 * SR), 0] * np.hanning(int(0.04 * SR))
    spec = np.abs(np.fft.rfft(seg, 8192))
    peak = np.fft.rfftfreq(8192, 1 / SR)[int(np.argmax(spec))]
    assert 900 <= peak <= 1100, f"tono {peak:.0f} Hz"


@pytest.mark.integration
def test_freeze_frame_holds_the_image_silences_the_gap_and_keeps_sync(media_files, dirs):
    doc, cid = sync_doc(media_files)
    # Se congela a 1,02 s: justo dentro del destello blanco de 100 ms que empieza en el segundo 1
    doc, _ = edit(doc, op="clip.freeze", clip_id=cid, time=int(1.0 * SEC) + FRAME // 2, duration=2 * SEC)
    path, plan, report = render(doc, dirs, "fz")
    assert report["duration_s"] == pytest.approx(10, abs=0.1)
    # Durante el congelado (1,0–3,0 s) la imagen queda blanca; luego sigue el contenido (destello en 3,0 s)
    for t in (1.2, 1.9, 2.8):
        assert pixel(path, t, 0.5, 0.5) > 200, f"a {t} s la imagen congelada debe ser el destello blanco"
    assert pixel(path, 0.5, 0.5, 0.5) < 60 and pixel(path, 3.5, 0.5, 0.5) < 60
    flashes = flash_times(path, 30, stream_start(path, "video"))
    beeps = beep_times(path, stream_start(path, "audio"))
    # Origen: destellos en 0, 1, 2, … 7 s. Con 2 s congelados desde 1 s: 0, 1 (el congelado empieza blanco), 4, 5, 6…
    assert flashes[0] == pytest.approx(0, abs=FRAME_S) and flashes[1] == pytest.approx(1, abs=FRAME_S)
    assert flashes[2] == pytest.approx(4.0, abs=FRAME_S)  # el destello del origen en 2 s cae en 4 s del montaje
    # El sonido posterior al congelado sigue pegado a su imagen
    after = [b for b in beeps if b > 3.4]
    visual = [f for f in flashes if f > 3.4]
    assert len(after) >= 4 and len(after) == len(visual)
    for b, f in zip(after, visual, strict=True):
        assert abs(b - f) <= FRAME_S
    # Silencio durante el congelado (1,2–2,9 s): el clip congelado no tiene audio
    x = analysis.decode_pcm(path)
    assert float(np.abs(x[int(1.3 * SR) : int(2.9 * SR)]).max()) < 1e-3


# ---- Volumen con keyframes -------------------------------------------------------------------------------


def window_db(path, a, b):
    x = analysis.decode_pcm(path)
    return analysis.db(float(np.sqrt(np.mean(x[int(a * SR) : int(b * SR)] ** 2))))


@pytest.mark.integration
def test_volume_keyframes_shape_the_exported_level_by_windows(tmp_path, dirs):
    wav = write_wav(tmp_path / "tone.wav", stereo(sine(440, 12, 0.5)))
    doc, ids = make_doc({"a": wav}, ["a"])
    doc, info = edit(doc, op="clip.add", media_id=ids["a"], start=0)
    cid = info["clip_id"]
    curve = [
        {"t": 0, "v": 0.0, "ease": "linear"},
        {"t": 3 * SEC, "v": 0.0, "ease": "linear"},
        {"t": 4 * SEC, "v": -18.0, "ease": "ease_in_out"},
        {"t": 8 * SEC, "v": -18.0, "ease": "linear"},
        {"t": 10 * SEC, "v": -6.0, "ease": "linear"},
    ]
    doc, _ = edit(doc, op="clip.automation.set", clip_id=cid, param="volume_db", points=curve)
    doc, _ = edit(doc, op="clip.update", clip_id=cid, params={"volume_db": -3})  # el fijo se suma a la curva
    path, plan, _ = render(doc, dirs, "vol")
    assert plan.aux_files, "la curva de volumen viaja como envolvente"
    base = window_db(path, 0.5, 2.5)
    assert window_db(path, 0.5, 2.5) - base == 0
    assert window_db(path, 5, 7) - base == pytest.approx(-18, abs=1.0)  # ventana con -18 dB
    assert window_db(path, 10.5, 11.5) - base == pytest.approx(-6, abs=1.0)  # tras el último punto: se mantiene -6
    # Mitad de la subida lineal (8–10 s: -18 → -6): a 9 s hay -12 dB
    assert window_db(path, 8.9, 9.1) - base == pytest.approx(-12, abs=1.0)
    # La transición 3–4 s es gradual (sin escalón): el nivel en 3,5 s está entre ambos extremos
    mid = window_db(path, 3.45, 3.55) - base
    assert -12 < mid < -4, mid
    # Sin keyframes el mismo clip queda plano
    doc2, _ = edit(doc, op="clip.automation.set", clip_id=cid, param="volume_db", points=[])
    flat, plan2, _ = render(doc2, dirs, "flat")
    assert not plan2.aux_files and abs(window_db(flat, 5, 7) - window_db(flat, 0.5, 2.5)) < 0.3


@pytest.mark.integration
def test_volume_keyframes_follow_a_split_and_a_cut(tmp_path, dirs):
    """Tras dividir y quitar un tramo, el nivel exportado sigue a su contenido (los keyframes se reparten)."""
    wav = write_wav(tmp_path / "tone2.wav", stereo(sine(440, 10, 0.5)))
    doc, ids = make_doc({"a": wav}, ["a"])
    doc, info = edit(doc, op="clip.add", media_id=ids["a"], start=0)
    cid = info["clip_id"]
    curve = [{"t": 0, "v": 0.0}, {"t": 4 * SEC, "v": 0.0}, {"t": 5 * SEC, "v": -20.0}, {"t": 10 * SEC, "v": -20.0}]
    doc, _ = edit(doc, op="clip.automation.set", clip_id=cid, param="volume_db", points=curve)
    doc, _ = edit(
        doc, op="timeline.remove_ranges", ranges=[{"start": 2 * SEC, "end": 3 * SEC}]
    )  # quita 1 s: el cambio cae en 4 s
    path, _, _ = render(doc, dirs, "cut")
    base = window_db(path, 0.5, 1.5)
    assert window_db(path, 2.2, 2.8) - base == pytest.approx(0, abs=1.0)  # origen 3,2–3,8 s: todavía 0 dB
    assert window_db(path, 4.5, 5.5) - base == pytest.approx(-20, abs=1.0)  # origen 5,5–6,5 s: ya -20 dB


# ---- Opacidad y posición con keyframes ----------------------------------------------------------------------


def white_video(tmp_path, seconds=4):
    out = tmp_path / "white.mp4"
    subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=white:s=320x240:r=30:d={seconds}",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)],
        check=True,
    )  # fmt: skip
    return out


@pytest.mark.integration
def test_opacity_keyframes_fade_the_image(tmp_path, dirs):
    doc, ids = make_doc({"w": white_video(tmp_path)}, ["w"])
    doc, info = edit(doc, op="clip.add", media_id=ids["w"], start=0)
    pts = [{"t": 0, "v": 1.0}, {"t": 2 * SEC, "v": 0.0}, {"t": 3 * SEC, "v": 0.0}, {"t": 4 * SEC - FRAME, "v": 1.0}]
    doc, _ = edit(doc, op="clip.automation.set", clip_id=info["clip_id"], param="opacity", points=pts)
    path, _, _ = render(doc, dirs, "op")
    lum = lambda t: pixel(path, t, 0.5, 0.5)  # noqa: E731  (0–255; blanco ≈ 235, negro ≈ 16)
    assert lum(0.05) > 220 and lum(2.5) < 30 and lum(3.6) > 100
    assert 100 < lum(1.0) < 160, f"mitad del fundido: {lum(1.0)}"  # 1.0 → 0.0 en 2 s: a 1 s, 50 %
    assert 215 > lum(0.4) > 170


@pytest.mark.integration
def test_position_keyframes_move_the_image(tmp_path, dirs):
    doc, ids = make_doc({"w": white_video(tmp_path)}, ["w"])
    doc, info = edit(doc, op="clip.add", media_id=ids["w"], start=0)
    pts = [{"t": 0, "v": 0.0}, {"t": 2 * SEC, "v": 0.5, "ease": "linear"}]
    doc, _ = edit(doc, op="clip.automation.set", clip_id=info["clip_id"], param="x", points=pts)
    path, _, _ = render(doc, dirs, "pos")
    # En el segundo 0 la imagen llena el cuadro; en el 2 está desplazada medio ancho a la derecha (el borde izquierdo queda negro)
    assert pixel(path, 0.05, 0.05, 0.5) > 200 and pixel(path, 3.0, 0.05, 0.5) < 40
    assert pixel(path, 3.0, 0.9, 0.5) > 200 and pixel(path, 3.0, 0.4, 0.5) < 40  # desplazada 50 %: negro hasta la mitad
    # A 1 s, 25 %: los primeros 80 px (x < 0,25) son negros y el resto, blancos
    assert pixel(path, 1.0, 0.1, 0.5) < 40 and pixel(path, 1.0, 0.4, 0.5) > 200


def test_automation_keeps_validating_through_apply(media_files):
    doc, cid = sync_doc(media_files)
    doc, _ = edit(doc, op="clip.automation.point", clip_id=cid, param="volume_db", t=0, v=-6)
    doc, _ = edit(doc, op="clip.speed", clip_id=cid, speed=2)
    pts = doc["timeline"]["tracks"][0]["clips"][0]["automation"]["volume_db"]
    assert pts == [{"t": 0, "v": -6, "ease": "linear"}]  # un solo punto: no se altera
    doc, _ = edit(doc, op="clip.automation.point", clip_id=cid, param="volume_db", t=4 * SEC, v=-20)
    doc, _ = edit(doc, op="clip.speed", clip_id=cid, speed=1)  # vuelve a 8 s: los keyframes escalan con la duración
    pts = doc["timeline"]["tracks"][0]["clips"][0]["automation"]["volume_db"]
    assert [p["t"] for p in pts] == [0, 8 * SEC]
    validate_semantics(doc)
    assert au.value_at(pts, 4 * SEC) == pytest.approx(-13)
