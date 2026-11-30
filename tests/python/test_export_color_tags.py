"""Etiquetas de color de las exportaciones (ETAPA4 §25.6 y §26).

FFmpeg 8 copia al codificador los primarios y la transferencia del fotograma e ignora -color_primaries / -color_trc, así
que el grafo debe terminar etiquetando los fotogramas como BT.709. Se comprueba con ffprobe en archivos reales: BT.709
desde un origen sin etiquetas, HDR PQ y HLG convertidos a SDR, los codificadores por CPU y los perfiles del proyecto."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from test_color import decode_frame, ffmpeg_exe
from timeline_helpers import SEC, edit, make_doc

from vedit_core.paths import get_paths
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.render.nested import intermediate_settings
from vedit_engine.render.plan import OUTPUT_COLOR_TAGS
from vedit_engine.render.profiles import load_profiles

BT709 = {"color_primaries": "bt709", "color_transfer": "bt709", "color_space": "bt709", "color_range": "tv"}


def color_tags(path: Path) -> dict:
    out = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffprobe), "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_name,width,height,color_primaries,color_transfer,color_space,color_range", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return json.loads(out)["streams"][0]


def one_clip_doc(path: Path) -> dict:
    doc, ids = make_doc({"m": path}, ["m"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["m"], start=0, duration=SEC)
    return doc


def small(**kw) -> ExportSettings:
    base = {"id": "t", "width": 320, "height": 240, "encoder": "libx264", "quality": "low", "fit": "contain"}
    return ExportSettings.from_profile(base, **kw)


def export(doc: dict, st: ExportSettings, tmp: Path, name: str) -> tuple[Path, object]:
    plan = build_plan(doc, st)
    report = run_export(plan, tmp / "e", tmp / "t", name)
    assert report["ok"], report["problems"]
    return Path(report["path"]), plan


def test_every_video_export_graph_ends_tagging_bt709(media_files):
    """El grafo de cada perfil del proyecto (y con subtítulos grabados) termina con las etiquetas BT.709 justo antes de
    [vout]: así llegan al archivo con cualquier codificador."""
    doc = one_clip_doc(media_files["clip_h264.mp4"])
    word = {"id": "w1", "text": "Color", "start": 0, "end": SEC // 2, "probability": 1.0}
    doc["captions"] = [{"id": "c", "media_id": doc["media"][0]["id"], "language": "es",
                        "created_at": "2026-11-07T00:00:00+00:00", "source": {},
                        "segments": [{"id": "s1", "words": [word]}]}]  # fmt: skip
    root = get_paths().root
    profiles = load_profiles(root / "config" / "export-profiles")
    assert profiles
    for profile in profiles:
        for subs in ("none", "burn"):
            plan = build_plan(doc, ExportSettings.from_profile(profile, subtitles=subs))
            assert plan.filter_graph.count(f"{OUTPUT_COLOR_TAGS}[vout]") == 1, (profile["id"], subs)


@pytest.mark.integration
def test_a_bt709_export_from_an_untagged_source_carries_all_tags(media_files, tmp_path):
    """El origen no declara su color (como muchas grabaciones de pantalla): la salida queda etiquetada BT.709 completa,
    con la resolución y el códec pedidos."""
    src = media_files["clip_h264.mp4"]
    assert color_tags(src).get("color_transfer") is None  # el origen no lleva etiquetas
    path, _ = export(one_clip_doc(src), small(), tmp_path, "bt709")
    tags = color_tags(path)
    assert {k: tags.get(k) for k in BT709} == BT709
    assert (tags["codec_name"], tags["width"], tags["height"]) == ("h264", 320, 240)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("encoder", "container", "extra", "codec", "fields"),
    [
        ("libx265", "mp4", {}, "hevc", BT709),
        ("libvpx-vp9", "webm", {}, "vp9", BT709),
        ("libvpx-vp9", "webm", {"alpha": True}, "vp9", BT709),
        ("prores_ks", "mov", {}, "prores", BT709),
        ("prores_ks", "mov", {"alpha": True}, "prores", BT709),
        ("dnxhd", "mov", {}, "dnxhd", BT709),
        # CineForm en MOV no guarda el rango (tampoco lo guardaba antes de la corrección): se comprueban los otros tres.
        ("cfhd", "mov", {}, "cfhd", {k: v for k, v in BT709.items() if k != "color_range"}),
    ],
)  # fmt: skip
def test_cpu_encoders_carry_the_tags(media_files, tmp_path, encoder, container, extra, codec, fields):
    path, _ = export(one_clip_doc(media_files["clip_h264.mp4"]), small(encoder=encoder, container=container, **extra),
                     tmp_path, f"{encoder}-{container}")  # fmt: skip
    tags = color_tags(path)
    assert tags["codec_name"] == codec
    assert {k: tags.get(k) for k in fields} == fields


@pytest.mark.integration
def test_the_nested_intermediate_carries_the_tags_it_declares(media_files, tmp_path):
    """El intermedio de los clips compuestos (FFV1) se describe como BT.709 en nested.py: el archivo debe decir lo mismo."""
    path, _ = export(one_clip_doc(media_files["clip_h264.mp4"]), intermediate_settings(small()), tmp_path, "ffv1")
    tags = color_tags(path)
    assert tags["codec_name"] == "ffv1" and {k: tags.get(k) for k in BT709} == BT709


def _hdr_source(tmp: Path, transfer: str) -> tuple[Path, Path]:
    """Referencia SDR (barras con detalle) y la misma imagen llevada a HDR (PQ o HLG, BT.2020, 10 bits) con zscale."""
    sdr = tmp / "sdr.mp4"
    hdr = tmp / f"{transfer}.mkv"
    subprocess.run(
        [ffmpeg_exe(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:d=1", "-vf",
         "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv,format=yuv420p",
         "-c:v", "libx264", "-crf", "12", str(sdr)],
        check=True,
    )  # fmt: skip
    subprocess.run(
        [ffmpeg_exe(), "-v", "error", "-y", "-i", str(sdr), "-vf",
         f"zscale=tin=bt709:min=bt709:pin=bt709:rin=tv:t={transfer}:m=bt2020nc:p=bt2020:r=tv:npl=100,format=yuv420p10le",
         "-c:v", "libx265", "-crf", "16", "-x265-params", "log-level=error",
         "-color_primaries", "bt2020", "-color_trc", transfer, "-colorspace", "bt2020nc", str(hdr)],
        check=True,
    )  # fmt: skip
    return sdr, hdr


@pytest.mark.integration
@pytest.mark.parametrize("transfer", ["smpte2084", "arib-std-b67"], ids=["pq", "hlg"])
def test_hdr_to_sdr_export_is_tagged_bt709_and_keeps_the_picture(tmp_path, transfer):
    """HDR (PQ o HLG) → SDR: el archivo dice BT.709 en las cuatro propiedades (antes decía «unknown» en primarios y
    transferencia) y la imagen conserva la estructura de la referencia SDR (sin quedar lavada ni negra)."""
    sdr, hdr = _hdr_source(tmp_path, transfer)
    assert color_tags(hdr)["color_transfer"] == transfer
    path, plan = export(one_clip_doc(hdr), small(width=640, height=360, quality="high"), tmp_path, transfer)
    assert plan.summary["hdr_clips"] == 1 and "tonemap" in plan.filter_graph
    tags = color_tags(path)
    assert {k: tags.get(k) for k in BT709} == BT709
    assert (tags["codec_name"], tags["width"], tags["height"]) == ("h264", 640, 360)
    out, ref = decode_frame(path).astype(float), decode_frame(sdr).astype(float)
    assert 40 < out.mean() < 215 and out.std() > 30
    corr = np.corrcoef(out.mean(axis=2).ravel(), ref.mean(axis=2).ravel())[0, 1]
    assert corr > 0.9, corr  # misma imagen, solo con otra curva de tono
