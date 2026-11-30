"""Secuencias anidadas (Fase 11): clips compuestos en el documento, sus operaciones y la validación."""

import copy

import numpy as np
import pytest
from timeline_helpers import SEC, edit, make_doc

from vedit_core.schemas import validate as validate_schema
from vedit_engine.timeline import TimelineError, validate_semantics


def _clips(tracks):
    return {c["id"]: (t, c) for t in tracks for c in t["clips"]}


@pytest.fixture
def montage(media_files):
    """Dos vídeos seguidos en V1, un título-imagen en V2 encima del primero y el audio del segundo separado."""
    doc, ids = make_doc({"v": media_files["sync.mp4"], "i": media_files["frame.png"]}, ["v", "i"])
    doc, a = edit(doc, op="clip.add", media_id=ids["v"], start=0, duration=2 * SEC)
    doc, b = edit(doc, op="clip.add", media_id=ids["v"], start=2 * SEC, duration=2 * SEC, source_in=SEC)
    doc, t = edit(doc, op="track.add", kind="video")  # las pistas de vídeo nuevas van arriba
    top = t["track_id"]
    doc, i = edit(doc, op="clip.add", media_id=ids["i"], track_id=top, start=SEC // 2, duration=SEC)
    doc, d = edit(doc, op="clip.detach_audio", clip_ids=[b["clip_id"]])
    return doc, {"a": a["clip_id"], "b": b["clip_id"], "i": i["clip_id"], "b_audio": d["clip_ids"][0]}


def test_compound_moves_the_clips_into_a_sequence_and_keeps_their_place(montage):
    doc, ids = montage
    before = copy.deepcopy(doc)
    doc, info = edit(doc, op="clip.compound", clip_ids=[ids["a"], ids["i"], ids["b"]], name="Intro")
    validate_schema("project", doc)
    (seq,) = doc["sequences"]
    assert seq["name"] == "Intro" and info["moved"] == 4  # el audio vinculado de «b» va con él
    inner = _clips(seq["tracks"])
    assert set(inner) == {ids["a"], ids["b"], ids["i"], ids["b_audio"]}
    assert inner[ids["i"]][1]["timeline_start"] == SEC // 2 and inner[ids["b"]][1]["timeline_start"] == 2 * SEC
    assert [t["kind"] for t in seq["tracks"]] == ["video", "video", "audio"]  # el orden de las pistas se conserva
    outer = _clips(doc["timeline"]["tracks"])
    assert list(outer) == [info["clip_id"]]
    track, compound = outer[info["clip_id"]]
    assert track["id"] == before["timeline"]["tracks"][0]["id"]  # la pista de vídeo más alta de la selección
    assert (compound["timeline_start"], compound["duration"], compound["media_id"]) == (0, 4 * SEC, None)

    # Deshacerlo devuelve cada clip a su pista y su tiempo (las pistas de dentro se insertan como nuevas).
    doc, _ = edit(doc, op="clip.uncompound", clip_id=info["clip_id"])
    assert "sequences" not in doc or doc["sequences"] == []
    back = _clips(doc["timeline"]["tracks"])
    for cid in ids.values():
        old = _clips(before["timeline"]["tracks"])[cid][1]
        assert back[cid][1] == old
    kinds = [t["kind"] for t in doc["timeline"]["tracks"] if t["clips"]]
    assert kinds == ["video", "video", "audio"]


def test_edits_inside_a_compound_and_trimming_it(montage):
    doc, ids = montage
    doc, info = edit(doc, op="clip.compound", clip_ids=[ids["a"], ids["b"]])
    seq_id, cid = info["sequence_id"], info["clip_id"]
    assert doc["sequences"][0]["name"] == "Clip compuesto 1"
    # Dentro: las operaciones de clips valen con `sequence` y no tocan la línea de tiempo principal.
    main = copy.deepcopy(doc["timeline"])
    doc, _ = edit(doc, op="clip.trim", clip_id=ids["b"], edge="end", time=3 * SEC, sequence=seq_id)
    assert doc["timeline"] == main
    assert _clips(doc["sequences"][0]["tracks"])[ids["b"]][1]["duration"] == SEC
    with pytest.raises(TimelineError) as err:
        edit(doc, op="marker.add", time=0, sequence=seq_id)
    assert err.value.code == "timeline.not_in_sequence"
    # El compuesto no se alarga más allá de su montaje (ahora dura 3 s), pero sí se acorta, divide y acelera.
    with pytest.raises(TimelineError) as err:
        edit(doc, op="clip.trim", clip_id=cid, edge="end", time=4 * SEC)
    assert err.value.code == "timeline.out_of_media"
    doc, _ = edit(doc, op="clip.trim", clip_id=cid, edge="start", time=SEC)
    doc, split = edit(doc, op="clip.split", clip_id=cid, time=2 * SEC)
    parts = [c for t in doc["timeline"]["tracks"] for c in t["clips"] if c.get("sequence") == seq_id]
    assert sorted(c["source_in"] for c in parts) == [SEC, 2 * SEC]  # dos instancias de la misma secuencia
    doc, _ = edit(doc, op="clip.speed", clip_id=parts[0]["id"], speed=2, ripple=True)
    # Renombrar cambia la secuencia y el nombre de sus clips.
    doc, _ = edit(doc, op="sequence.rename", sequence_id=seq_id, name="Escena 1")
    assert {c["name"] for t in doc["timeline"]["tracks"] for c in t["clips"] if c.get("sequence")} == {"Escena 1"}
    # Borrar todas las instancias quita la secuencia.
    for c in [c for t in doc["timeline"]["tracks"] for c in t["clips"] if c.get("sequence")]:
        doc, _ = edit(doc, op="clip.delete", clip_ids=[c["id"]])
    assert doc["sequences"] == []


def test_uncompound_trims_to_the_window_and_copies_a_shared_sequence(montage):
    doc, ids = montage
    doc, info = edit(doc, op="clip.compound", clip_ids=[ids["a"], ids["b"]])
    cid = info["clip_id"]
    doc, _ = edit(doc, op="clip.trim", clip_id=cid, edge="start", time=SEC)
    doc, split = edit(doc, op="clip.split", clip_id=cid, time=3 * SEC)
    doc, _ = edit(doc, op="clip.uncompound", clip_id=split["clip_id"] if "clip_id" in split else cid)
    # Queda la otra instancia: la secuencia se conserva y los clips devueltos son copias con ids nuevos.
    assert len(doc["sequences"]) == 1
    loose = [c for t in doc["timeline"]["tracks"] for c in t["clips"] if not c.get("sequence")]
    moved = {ids["a"], ids["b"], ids["b_audio"]}
    returned = [c for c in loose if c["id"] != ids["i"]]
    assert returned and not moved & {c["id"] for c in returned}
    covered = sorted((c["timeline_start"], c["timeline_start"] + c["duration"]) for c in returned)
    lo = min(a for a, _ in covered)
    assert lo >= SEC  # recortado al tramo que mostraba el compuesto


def test_uncompound_refuses_settings_it_cannot_spread(montage):
    doc, ids = montage
    doc, info = edit(doc, op="clip.compound", clip_ids=[ids["a"]])
    doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params={"opacity": 0.5})
    with pytest.raises(TimelineError) as err:
        edit(doc, op="clip.uncompound", clip_id=info["clip_id"])
    assert err.value.code == "timeline.compound_has_settings"


def test_compound_refusals(montage):
    doc, ids = montage
    doc, _ = edit(doc, op="clip.unlink", clip_ids=[ids["b_audio"]])
    with pytest.raises(TimelineError) as err:  # solo audio: el compuesto necesita una pista de vídeo
        edit(doc, op="clip.compound", clip_ids=[ids["b_audio"]])
    assert "pista de vídeo" in err.value.user_message
    with pytest.raises(TimelineError) as err:  # «b», sin elegir, está en V1 dentro del tramo
        edit(doc, op="clip.compound", clip_ids=[ids["a"], ids["b_audio"]])
    assert err.value.code == "timeline.overlap"
    doc, _ = edit(doc, op="clip.compound", clip_ids=[ids["a"]], name="Uno")
    with pytest.raises(TimelineError) as err:
        edit(doc, op="clip.compound", clip_ids=[ids["b"]], name="uno")
    assert err.value.code == "timeline.bad_sequence"


def test_validation_rejects_cycles_depth_and_media_settings(montage):
    doc, ids = montage
    doc, one = edit(doc, op="clip.compound", clip_ids=[ids["a"]], name="Uno")
    bad = copy.deepcopy(doc)
    # Un ciclo: la secuencia contiene un compuesto de sí misma.
    seq = bad["sequences"][0]
    seq["tracks"][0]["clips"].append({"id": "loop", "media_id": None, "sequence": seq["id"], "source_in": 0,
                                       "timeline_start": 10 * SEC, "duration": SEC})  # fmt: skip
    with pytest.raises(TimelineError) as err:
        validate_semantics(bad)
    assert err.value.code == "timeline.nesting_cycle"
    # Cinco niveles: uno de más.
    deep = doc
    for level in range(4):
        top = next(c for t in deep["timeline"]["tracks"] for c in t["clips"] if c.get("sequence"))
        if level < 3:
            deep, _ = edit(deep, op="clip.compound", clip_ids=[top["id"]], name=f"Nivel {level + 2}")
        else:
            with pytest.raises(TimelineError) as err:
                edit(deep, op="clip.compound", clip_ids=[top["id"]], name="Nivel 5")
            assert err.value.code == "timeline.nesting_too_deep"
    with pytest.raises(TimelineError) as err:
        edit(
            doc,
            op="clip.update",
            clip_id=one["clip_id"],
            params={"stabilize": {"file": "x", "from": 0, "smoothing": 10}},
        )
    assert err.value.code in ("timeline.incompatible", "timeline.bad_param")


# ---- Exportación ---------------------------------------------------------------------------------------------------


def _png(path, color: str):
    import subprocess

    from vedit_engine.media import ffmpeg

    subprocess.run([str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=320x180",
                    "-frames:v", "1", str(path)], check=True)  # fmt: skip
    return path


def _export(tmp_path, doc, name):
    from vedit_engine.cache import ContentCache
    from vedit_engine.render import ExportSettings, build_plan, run_export
    from vedit_engine.render.nested import render_nested

    st = ExportSettings(width=320, height=180, fps=None, encoder="libx264", quality="high", fit="contain")
    cache = ContentCache(tmp_path / "cache")
    flat, info = render_nested(doc, st, cache, tmp_path / "tmp")
    report = run_export(build_plan(flat, st), tmp_path / "out", tmp_path / "tmp", name)
    assert report["ok"], report["problems"]
    return report["path"], info


@pytest.fixture
def layered(media_files, tmp_path):
    """V1: el vídeo de sincronía (destellos y pitidos); V2: un cuadro rojo a media escala, desplazado a la izquierda."""
    red = _png(tmp_path / "rojo.png", "0xdc1e1e")
    doc, ids = make_doc({"v": media_files["sync.mp4"], "r": red}, ["v", "r"])
    doc, a = edit(doc, op="clip.add", media_id=ids["v"], start=0, duration=3 * SEC)
    doc, t = edit(doc, op="track.add", kind="video")
    doc, r = edit(doc, op="clip.add", media_id=ids["r"], track_id=t["track_id"], start=SEC // 2, duration=2 * SEC)
    doc, _ = edit(doc, op="clip.update", clip_id=r["clip_id"], params={"scale": 0.5, "x": -0.25})
    return doc, a["clip_id"], r["clip_id"]


@pytest.mark.integration
def test_a_plain_compound_exports_exactly_like_its_clips(tmp_path, layered):
    from timeline_helpers import beep_times, flash_times

    from vedit_engine.color.analysis import extract_frame

    doc, a, r = layered
    flat_path, _ = _export(tmp_path / "plano", doc, "plano")
    nested_doc, _ = edit(doc, op="clip.compound", clip_ids=[a, r])
    nested_path, info = _export(tmp_path / "anidado", nested_doc, "anidado")
    assert (info["nested_sequences"], info["nested_rendered"], info["warnings"]) == (1, 1, [])
    for t in (0.25, 1.0, 2.0, 2.75):
        f1 = extract_frame(flat_path, t, 320).astype(float)
        f2 = extract_frame(nested_path, t, 320).astype(float)
        assert np.abs(f1 - f2).mean() < 2.0, t  # el intermedio es sin pérdida: solo cambia el redondeo del alfa
    assert flash_times(nested_path, 30) == pytest.approx(flash_times(flat_path, 30), abs=1 / 30)
    assert beep_times(nested_path) == pytest.approx(beep_times(flat_path), abs=0.01)
    # Una segunda exportación sin cambios reutiliza el intermedio.
    _, again = _export(tmp_path / "anidado", nested_doc, "otra")
    assert (again["nested_sequences"], again["nested_rendered"]) == (1, 0)


@pytest.mark.integration
def test_settings_of_the_compound_apply_to_the_whole_group(tmp_path, layered, media_files):
    from vedit_engine.color.analysis import extract_frame

    doc, a, r = layered
    doc, info = edit(doc, op="clip.compound", clip_ids=[a, r])
    # Mitad de tamaño y a la derecha: el vídeo Y el cuadro rojo (de dentro) se mueven juntos; lo demás queda negro.
    doc, _ = edit(doc, op="clip.update", clip_id=info["clip_id"], params={"scale": 0.5, "x": 0.25})
    path, _ = _export(tmp_path, doc, "grupo")
    frame = extract_frame(path, 1.0, 320).astype(float)
    assert frame[:, :150].mean() < 20  # la mitad izquierda, vacía
    # El cuadro rojo estaba a la izquierda del cuadro entero; ahora, a la izquierda de la mitad derecha (x ≈ 0,5–0,625).
    red = frame[80:100, 170:190].reshape(-1, 3).mean(axis=0)
    assert red[0] > 150 and red[2] < 80, red


@pytest.mark.integration
def test_a_compound_inside_another_compound_exports(tmp_path, layered):
    from timeline_helpers import beep_times

    doc, a, r = layered
    doc, inner = edit(doc, op="clip.compound", clip_ids=[a, r], name="Dentro")
    doc, outer = edit(doc, op="clip.compound", clip_ids=[inner["clip_id"]], name="Fuera")
    path, info = _export(tmp_path, doc, "doble")
    assert info["nested_sequences"] == 2
    assert beep_times(path)  # el sonido atraviesa los dos niveles


@pytest.mark.integration
def test_what_the_compound_does_not_cover_shows_the_tracks_below(tmp_path, media_files):
    from vedit_engine.color.analysis import extract_frame

    blue, red = _png(tmp_path / "azul.png", "0x1e1edc"), _png(tmp_path / "rojo.png", "0xdc1e1e")
    doc, ids = make_doc({"b": blue, "r": red}, ["b", "r"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["b"], start=0, duration=2 * SEC)
    doc, t = edit(doc, op="track.add", kind="video")
    doc, r = edit(doc, op="clip.add", media_id=ids["r"], track_id=t["track_id"], start=0, duration=2 * SEC)
    doc, _ = edit(doc, op="clip.update", clip_id=r["clip_id"], params={"scale": 0.5, "opacity": 0.6, "rotation": 30})
    flat_path, _ = _export(tmp_path / "plano", doc, "plano")
    doc, _ = edit(doc, op="clip.compound", clip_ids=[r["clip_id"]])
    nested_path, _ = _export(tmp_path / "anidado", doc, "anidado")
    f1, f2 = (extract_frame(p, 1.0, 320).astype(float) for p in (flat_path, nested_path))
    assert f1[10, 10][2] > 180 and f2[10, 10][2] > 180  # esquina: el fondo azul, visible a través del compuesto
    assert np.abs(f1[90, 160] - f2[90, 160]).max() < 4  # el interior semitransparente, igual
    # En el borde duro del cuadro girado el color se submuestrea (4:2:0) dos veces, en el intermedio y en la salida: una
    # franja de 1–2 px puede cambiar. Medido: 841 de 57 600 píxeles (1,5 %) con más de 30 de diferencia, media 0,8.
    diff = np.abs(f1 - f2).max(axis=2)
    assert np.abs(f1 - f2).mean() < 1.5 and (diff > 30).mean() < 0.03
