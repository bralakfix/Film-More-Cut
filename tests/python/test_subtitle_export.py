"""Subtítulos en la exportación real: grabados en la imagen, pista seleccionable, archivos independientes y
sincronía con el montaje final tras cortar. Usa FFmpeg y libass de verdad."""

import itertools
from pathlib import Path

import pytest
from timeline_helpers import SEC, count_pixels, edit, make_doc, stream_info

from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_engine.captions import parse_ass, parse_srt, parse_vtt, project_cues
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.render.plan import filter_path

pytestmark = pytest.mark.integration


def settings(**kw) -> ExportSettings:
    base = {"width": 640, "height": 480, "fps": None, "encoder": "libx264", "quality": "low", "fit": "contain"}
    return ExportSettings(**{**base, **kw})


def caption_set(media_id: str, spec: list[tuple[float, str]], language="es") -> dict:
    """Subtítulos de prueba: cada entrada es (inicio en s de origen, texto); cada palabra dura 0,3 s."""
    n = itertools.count(1)
    segments = []
    for start, text in spec:
        words, t = [], start
        for tok in text.split():
            words.append(
                {
                    "id": f"w{next(n)}",
                    "text": tok,
                    "start": int(t * SEC),
                    "end": int((t + 0.3) * SEC),
                    "probability": 0.95,
                }
            )
            t += 0.35
        segments.append({"id": f"s{next(n)}", "words": words})
    return {
        "id": "set1",
        "media_id": media_id,
        "language": language,
        "created_at": "2026-10-20T00:00:00+00:00",
        "source": {},
        "segments": segments,
    }


@pytest.fixture
def dirs(tmp_path):
    return tmp_path / "exports", tmp_path / "temp"


def project(media_files, clips, captions, style=None):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    mid = ids["sync.mp4"]
    doc, info = edit(doc, op="track.add", kind="video")
    for start, src, dur in clips:
        doc, _ = edit(
            doc,
            op="clip.add",
            media_id=mid,
            start=int(start * SEC),
            source_in=int(src * SEC),
            duration=int(dur * SEC),
            track_id=info["track_id"],
        )
    doc, _ = edit(doc, op="captions.set", set=caption_set(mid, captions))
    if style:
        doc, _ = edit(doc, op="caption.style", style=style)
    return doc


def export(doc, st, dirs, name="out"):
    return run_export(build_plan(doc, st), dirs[0], dirs[1], name)


def bright_text(r, g, b):
    return (r > 200) & (g > 200) & (b > 200)


BOTTOM = (0.0, 0.62, 1.0, 1.0)
SPEC = [(0.5, "Hola mundo"), (4.0, "Segundo texto aquí"), (6.0, "Tercera frase")]


def test_burned_subtitles_appear_exactly_when_the_cue_is_active(media_files, dirs):
    doc = project(media_files, [(0, 0, 8)], SPEC)
    plain = export(doc, settings(), dirs, "plain")
    burned = export(doc, settings(subtitles="burn"), dirs, "burned")
    assert plain["ok"] and burned["ok"]
    cues = project_cues(doc)
    assert len(cues) == 3
    # Con cue activo (a mitad del subtítulo, sobre fondo negro) hay texto blanco abajo; sin él, no.
    for cue in cues:
        mid = (cue["start"] + cue["end"]) / 2 / SEC
        assert count_pixels(burned["path"], mid, bright_text, BOTTOM) > 150, f"falta texto en {mid:.2f} s"
        assert count_pixels(plain["path"], mid, bright_text, BOTTOM) == 0
    # (el video de prueba destella en blanco cada segundo entero: se evitan esos instantes)
    for quiet in (3.4, 5.6, 7.5):
        assert count_pixels(burned["path"], quiet, bright_text, BOTTOM) == 0, (
            f"hay texto fuera de un subtítulo en {quiet} s"
        )
    assert not list(dirs[1].glob("*")), "no quedan archivos temporales (ASS, SRT, filtros)"


def test_subtitles_follow_the_cut_montage(media_files, dirs):
    """Se elimina 1,5–3,5 s del origen. Los subtítulos del origen en 4,0 s y 6,0 s pasan a 2,0 s y 4,0 s del montaje."""
    doc = project(media_files, [(0, 0, 1.5), (1.5, 3.5, 4.5)], SPEC)
    cues = project_cues(doc)
    assert [round(c["start"] / SEC, 2) for c in cues] == [0.5, 2.0, 4.0]
    report = export(doc, settings(subtitles="burn", sidecars=("srt", "vtt", "ass")), dirs, "cut")
    assert report["ok"] and len(report["sidecars"]) == 3
    out = Path(report["path"])
    srt = parse_srt(out.with_suffix(".srt").read_text(encoding="utf-8"))
    assert [round(c["start_ms"] / 1000, 2) for c in srt] == [0.5, 2.0, 4.0]
    assert [c["text"] for c in srt] == ["Hola mundo", "Segundo texto aquí", "Tercera frase"]
    # En el video final: texto en el 2.º subtítulo, nada en el hueco de 1,5-2,0 s ni antes del 3.º
    assert count_pixels(report["path"], 2.4, bright_text, BOTTOM) > 150
    assert count_pixels(report["path"], 1.7, bright_text, BOTTOM) == 0
    assert count_pixels(report["path"], 3.3, bright_text, BOTTOM) == 0
    assert count_pixels(report["path"], 4.4, bright_text, BOTTOM) > 100


def test_sidecar_files_roundtrip_and_match_cues(media_files, dirs):
    doc = project(media_files, [(2, 0, 8)], SPEC)
    cues = project_cues(doc)
    report = export(doc, settings(sidecars=("srt", "vtt", "ass")), dirs, "side")
    out = Path(report["path"])
    for ext, parse in (("srt", parse_srt), ("vtt", parse_vtt), ("ass", parse_ass)):
        parsed = parse(out.with_suffix(f".{ext}").read_text(encoding="utf-8"))
        assert len(parsed) == len(cues), ext
        for p, c in zip(parsed, cues, strict=True):
            assert (
                abs(p["start_ms"] - c["start"] * 1000 / tb.FLICKS_PER_SECOND) <= 10
                and " ".join(p["text"].split()) == c["text"]
            )
    assert report["subtitles"] == [], "sin pista seleccionable ni grabado, el video no lleva subtítulos"
    assert count_pixels(report["path"], cues[0]["start"] / SEC + 0.3, bright_text, BOTTOM) == 0


def test_selectable_track_in_mp4(media_files, dirs):
    doc = project(media_files, [(0, 0, 8)], SPEC)
    report = export(doc, settings(subtitles="track"), dirs, "track")
    assert report["ok"] and report["subtitles"] == [{"codec": "mov_text", "language": "spa"}]
    streams = stream_info(Path(report["path"]))["streams"]
    assert [s["codec_type"] for s in streams].count("subtitle") == 1
    # No se grabó en la imagen: sin texto visible.
    assert count_pixels(report["path"], 0.8, bright_text, BOTTOM) == 0
    # El texto de la pista es el de los subtítulos.
    import subprocess

    from vedit_engine.media import ffmpeg

    text = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-i", report["path"], "-map", "0:s:0", "-f", "srt", "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    assert [c["text"] for c in parse_srt(text)] == ["Hola mundo", "Segundo texto aquí", "Tercera frase"]


def test_highlight_mode_colors_only_the_active_word(media_files, dirs):
    style = {"mode": "highlight", "highlight_color": "#FF0000", "color": "#FFFFFF", "uppercase": True, "size": 8}
    doc = project(media_files, [(0, 0, 8)], [(1.0, "uno dos tres")], style)
    report = export(doc, settings(subtitles="burn"), dirs, "hl")
    red = lambda r, g, b: (r > 180) & (g < 80) & (b < 80)  # noqa: E731
    white = bright_text
    # Palabra activa en t=1.2 (primera) y en t=1.9 (tercera): hay rojo en ambos y también blanco (las otras palabras).
    for t in (1.2, 1.9):
        assert count_pixels(report["path"], t, red, BOTTOM) > 40, t
        assert count_pixels(report["path"], t, white, BOTTOM) > 40, t
    # En modo convencional no hay rojo.
    conv = project(
        media_files, [(0, 0, 8)], [(1.0, "uno dos tres")], {"highlight_color": "#FF0000", "uppercase": True, "size": 8}
    )
    plain = export(conv, settings(subtitles="burn"), dirs, "conv")
    assert count_pixels(plain["path"], 1.2, red, BOTTOM) == 0


def test_word_by_word_mode_shows_one_word_at_a_time(media_files, dirs):
    style = {"mode": "word", "size": 12, "uppercase": True, "position": "middle"}
    doc = project(media_files, [(0, 0, 8)], [(1.0, "uno dos tres")], style)
    report = export(doc, settings(subtitles="burn"), dirs, "word")
    middle = (0.0, 0.3, 1.0, 0.7)
    first = count_pixels(report["path"], 1.2, bright_text, middle)
    third = count_pixels(report["path"], 1.9, bright_text, middle)
    assert first > 200 and third > 200
    # «uno» y «dos» cabrían juntas en una línea: con una sola palabra visible, el ancho cubierto es menor que el de la frase completa.
    conv = project(
        media_files, [(0, 0, 8)], [(1.0, "uno dos tres")], {"size": 12, "uppercase": True, "position": "middle"}
    )
    full = export(conv, settings(subtitles="burn"), dirs, "full")
    assert count_pixels(full["path"], 1.2, bright_text, middle) > 1.5 * first


def test_no_visible_captions_is_a_clear_error(media_files):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=2 * SEC)
    with pytest.raises(VeditError) as exc:
        build_plan(doc, settings(subtitles="burn"))
    assert exc.value.code == "render.no_captions"
    with pytest.raises(VeditError) as exc:
        ExportSettings.from_profile(
            {"id": "x", "width": 640, "height": 480, "encoder": "libx264", "quality": "low", "fit": "contain"},
            subtitles="bordado",
        )
    assert exc.value.code == "export.bad_subtitles"


def test_filter_path_escaping():
    assert filter_path(Path("D:/Mis videos/temp/a b.ass")) == "D\\:/Mis videos/temp/a b.ass"
