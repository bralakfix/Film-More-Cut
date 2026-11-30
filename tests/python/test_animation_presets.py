"""Pruebas del catálogo de presets de animación (Tarea A11)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from p6_helpers import ff, settings
from timeline_helpers import SEC, edit, make_doc, stream_info

from vedit_core.schemas import validate as validate_schema
from vedit_engine import animations as an
from vedit_engine import automation as au
from vedit_engine.render import build_plan, run_export

ROOT = Path(__file__).resolve().parents[2]
PRESETS_DIR = ROOT / "config" / "animations" / "presets"

NEW_IN = (
    "aparecer-suave",
    "deslizar-izquierda",
    "deslizar-derecha",
    "deslizar-arriba",
    "deslizar-abajo",
    "acercamiento-entrada",
    "giro-entrada",
    "caida-rebote",
)
NEW_OUT = (
    "desvanecer-suave",
    "salir-izquierda",
    "salir-derecha",
    "salir-arriba",
    "salir-abajo",
    "acercamiento-salida",
    "giro-salida",
    "deslizar-y-ocultar",
)
NEW_LOOP = (
    "flotar",
    "balanceo",
    "temblor-suave",
    "parpadeo-suave",
    "respiracion",
    "vaiven-horizontal",
    "sacudida-giro",
    "pulso-y-brillo",
)

EXPORT_SAMPLES = (
    "deslizar-izquierda",
    "giro-entrada",
    "desvanecer-suave",
    "acercamiento-salida",
    "flotar",
    "balanceo",
)


def _all_preset_files() -> list[Path]:
    return sorted(PRESETS_DIR.glob("*.json"))


def _clip_doc(dur_flicks: int) -> tuple[dict, str]:
    probe = {
        "container": "mov,mp4",
        "duration": 10 * SEC,
        "audio": None,
        "video": {"codec": "h264", "width": 320, "height": 180, "fps": {"num": 30, "den": 1}, "rotation": 0},
    }
    media = {
        "id": "v1",
        "path": "x.mp4",
        "kind": "video",
        "fingerprint": "f1",
        "origin": "user",
        "duration": 10 * SEC,
        "probe": probe,
    }
    doc = {
        "schema_version": 4,
        "id": "presets-test",
        "name": "Presets",
        "created_at": "2026-11-30T00:00:00+00:00",
        "settings": {"width": 320, "height": 180, "fps": {"num": 30, "den": 1}, "sample_rate": 48000},
        "media": [media],
        "timeline": {"tracks": []},
        "captions": [],
    }
    doc, info = edit(doc, op="clip.add", media_id="v1", start=0, duration=dur_flicks)
    return doc, info["clip_id"]


def test_catalog_has_at_least_eight_presets_per_kind_and_all_are_valid():
    """Todos los JSON del catálogo validan contra `animation-preset.schema.json` y `animations.check_preset`."""
    files = _all_preset_files()
    loaded = an.load_presets(PRESETS_DIR)
    assert len(loaded) == len(files), "Algún archivo del catálogo fue omitido por inválido"

    by_id = {p["id"]: p for p in loaded}
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        validate_schema("animation-preset", data)
        an.check_preset(data)
        assert data["id"] == path.stem
        assert data["name"].strip()
        assert data.get("description", "").strip()
        if "zoom" in data["tracks"]:
            assert all(pt["v"] >= 1.0 for pt in data["tracks"]["zoom"])

    for pid in NEW_IN + NEW_OUT + NEW_LOOP:
        assert pid in by_id

    for kind in ("in", "out", "loop"):
        assert sum(1 for p in loaded if p["kind"] == kind) >= 8


@pytest.mark.parametrize("preset_path", _all_preset_files(), ids=lambda p: p.stem)
@pytest.mark.parametrize("seconds", [0.3, 1.0, 3.0])
def test_every_preset_expands_without_error_across_durations(preset_path: Path, seconds: float):
    """Cada preset se expande a keyframes válidos de `automation` a 0,3 s, 1,0 s y 3,0 s."""
    preset = json.loads(preset_path.read_text(encoding="utf-8"))
    dur_flicks = round(seconds * SEC)
    doc, cid = _clip_doc(dur_flicks)
    doc, _ = edit(doc, op="clip.animate", clip_ids=[cid], slot=preset["kind"], preset=preset)

    clip = doc["timeline"]["tracks"][0]["clips"][0]
    assert clip["animations"][preset["kind"]]["preset"] == preset["id"]
    au.validate(clip["automation"], clip["duration"])
    for param in preset["tracks"]:
        pts = clip["automation"][param]
        assert len(pts) >= 2
        assert all(0 <= p["t"] <= dur_flicks for p in pts)


@pytest.mark.integration
@pytest.mark.parametrize("preset_id", EXPORT_SAMPLES)
def test_real_ffmpeg_export_and_ffprobe_for_two_presets_per_kind(tmp_path: Path, preset_id: str):
    """Exportación real con FFmpeg y verificación con ffprobe para 2 presets nuevos de cada tipo."""
    src = tmp_path / "src.mp4"
    subprocess.run(
        [
            ff(),
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x180:r=15:d=1.5",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(src),
        ],
        check=True,
    )
    preset = json.loads((PRESETS_DIR / f"{preset_id}.json").read_text(encoding="utf-8"))
    doc, ids = make_doc({"src.mp4": src}, ["src.mp4"])
    doc["settings"] = {"width": 320, "height": 180, "fps": {"num": 15, "den": 1}, "sample_rate": 48000}
    doc, info = edit(doc, op="clip.add", media_id=ids["src.mp4"], start=0, duration=round(1.5 * SEC))
    cid = info["clip_id"]
    doc, _ = edit(doc, op="clip.animate", clip_ids=[cid], slot=preset["kind"], preset=preset)

    plan = build_plan(doc, settings(w=320, h=180))
    report = run_export(plan, tmp_path / "exports", tmp_path / "tmp", preset_id, scene_cache=tmp_path / "scenes")
    assert report["ok"], report["problems"]
    out_mp4 = Path(report["path"])
    assert out_mp4.is_file() and out_mp4.stat().st_size > 0

    info_probe = stream_info(out_mp4)
    vstream = next(s for s in info_probe["streams"] if s["codec_type"] == "video")
    assert vstream["codec_name"] == "h264"
    assert (vstream["width"], vstream["height"]) == (320, 180)
    assert float(info_probe["format"]["duration"]) >= 1.2
