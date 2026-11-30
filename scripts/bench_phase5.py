"""Benchmark de la Fase 5 (audio, keyframes, velocidad y color) sobre archivos reales exportados con FFmpeg.

Uso:  .\\.venv\\Scripts\\python.exe scripts\\bench_phase5.py
Resultados en temp\\bench_phase5.json y en pantalla (alimenta docs/RENDIMIENTO.md). Requiere el medio de 10 min de
`scripts\\bench_ai.py` (se genera si falta) y la voz «Sabina» de Windows.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "python"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
sys.path.insert(0, str(ROOT / "scripts"))

import numpy as np  # noqa: E402
from audio_helpers import SR, stereo, white_noise, write_wav  # noqa: E402
from bench_ai import build_media  # noqa: E402
from test_color import delta_e, make_patch_video  # noqa: E402
from timeline_helpers import SEC, edit, make_doc  # noqa: E402

from vedit_ai.audio import speech_spans  # noqa: E402
from vedit_engine.audio import analysis  # noqa: E402
from vedit_engine.render import ExportSettings, build_plan, run_export  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="bench5_", dir=ROOT / "temp"))
RESULT: dict = {}


def settings(**kw) -> ExportSettings:
    base = {"width": 640, "height": 360, "fps": None, "encoder": "libx264", "quality": "low", "fit": "contain"}
    return ExportSettings(**{**base, **kw})


def export(doc, name, **kw):
    plan = build_plan(doc, settings(**kw))
    t = time.perf_counter()
    report = run_export(plan, TMP / "exp", TMP / "tmp", name)
    return report, time.perf_counter() - t


def main() -> None:
    mp4, spans, _ = build_media(24)
    duration = spans[-1]["end"]
    print(f"Medio: {duration / 60:.1f} min\n")
    doc, ids = make_doc({"v": mp4}, ["v"])
    doc, info = edit(doc, op="clip.add", media_id=ids["v"], start=0)
    voice = info["clip_id"]

    # 1) Normalización de sonoridad en dos pasadas
    base, t_base = export(doc, "base")
    norm, t_norm = export(doc, "norm", loudness_lufs=-14)
    loud = norm["loudness"]
    RESULT["loudness"] = {
        "export_s": round(t_base, 1), "export_normalized_s": round(t_norm, 1), "overhead_s": round(t_norm - t_base, 1),
        "input_lufs": loud["input_lufs"], "achieved_lufs": loud["achieved_lufs"], "target": -14,
        "true_peak_dbtp": loud["true_peak_dbtp"], "within_1lu": loud["within_tolerance"],
    }  # fmt: skip
    print("Sonoridad:", RESULT["loudness"])

    # 2) Ducking guiado por VAD con música de fondo
    music = write_wav(TMP / "music.wav", stereo(white_noise(duration + 1, rms_db=-24, seed=5)))
    doc2, ids2 = make_doc({"v": mp4, "m": music}, ["v", "m"])
    doc2, i1 = edit(doc2, op="clip.add", media_id=ids2["v"], start=0)
    doc2, i2 = edit(doc2, op="track.add", kind="music")
    doc2, i3 = edit(
        doc2, op="clip.add", media_id=ids2["m"], start=0, duration=int(duration * SEC), track_id=i2["track_id"]
    )
    t = time.perf_counter()
    found = speech_spans(mp4)
    vad_s = time.perf_counter() - t
    sp = [{"start": int(a * SEC), "end": int(b * SEC)} for a, b in found]
    doc2, d_info = edit(doc2, op="audio.duck", music_clip_ids=[i3["clip_id"]], spans=sp)
    points = doc2["timeline"]["tracks"][1]["clips"][0]["automation"]["volume_db"]
    for t in doc2["timeline"]["tracks"]:
        if t["kind"] == "video":
            t["muted"] = True
    music_only, t_duck = export_music_only(doc2)
    truth = [s for s in spans if s["kind"] in ("k", "x")]
    quiet = max(
        (s for s in spans if s["kind"] == "s" and s["end"] - s["start"] >= 2.0), key=lambda s: s["end"] - s["start"]
    )
    x = analysis.decode_pcm(Path(music_only["path"]))
    win = lambda a, b: analysis.db(float(np.sqrt(np.mean(x[int(a * SR) : int(b * SR)] ** 2))))  # noqa: E731
    ref = win(quiet["start"] + 1.0, quiet["end"] - 0.8)
    drops = []
    for s in truth:
        if s["end"] - s["start"] >= 1.8:
            drops.append(ref - win(s["start"] + 0.4, s["end"] - 0.3))
    RESULT["ducking"] = {
        "vad_s": round(vad_s, 2), "speech_spans": len(found), "keyframes": len(points),
        "export_with_envelope_s": round(t_duck, 1),
        "reduction_db_min": round(min(drops), 1), "reduction_db_mean": round(float(np.mean(drops)), 1), "windows": len(drops),
    }  # fmt: skip
    print("Ducking:", RESULT["ducking"])

    # 3) Reducción de ruido (afftdn) y filtros
    noisy = write_wav(TMP / "noisy.wav", stereo(white_noise(600, rms_db=-46)))
    doc3, ids3 = make_doc({"n": noisy}, ["n"])
    doc3, i = edit(doc3, op="clip.add", media_id=ids3["n"], start=0)
    _, t_plain = export(doc3, "n0")
    doc3, _ = edit(
        doc3,
        op="clip.update",
        clip_id=i["clip_id"],
        params={"denoise_db": 24, "denoise_floor_db": -46, "hum_hz": 60, "eq_low_db": -3, "comp_ratio": 3},
    )
    rep3, t_proc = export(doc3, "n1")
    before = analysis.noise_floor_db(analysis.decode_pcm(noisy, duration_s=60))
    after = analysis.noise_floor_db(analysis.decode_pcm(Path(rep3["path"]), duration_s=60))
    RESULT["audio_chain"] = {
        "audio_s": 600, "export_plain_s": round(t_plain, 1), "export_chain_s": round(t_proc, 1),
        "chain_realtime_factor": round(600 / max(0.1, t_proc - t_plain + 0.1), 0),
        "noise_floor_before_db": round(before, 1), "noise_floor_after_db": round(after, 1),
    }  # fmt: skip
    print("Cadena de audio:", RESULT["audio_chain"])

    # 4) Velocidad constante
    doc4, _ = edit(doc, op="clip.speed", clip_id=voice, speed=2)
    rep4, t_speed = export(doc4, "s2")
    RESULT["speed"] = {"factor": 2, "export_s": round(t_speed, 1), "result_duration_s": rep4["duration_s"]}
    print("Velocidad 2×:", RESULT["speed"])

    # 5) Color 1080p: coste de la LUT y de la opacidad con keyframes
    patches = make_patch_video(TMP / "patches.mp4", 1920, 1080, "bt709", True, 20)
    doc5, ids5 = make_doc({"p": patches}, ["p"])
    doc5, i5 = edit(doc5, op="clip.add", media_id=ids5["p"], start=0)
    hd = {"width": 1920, "height": 1080}
    _, t0 = export(doc5, "c0", **hd)
    doc5c, _ = edit(
        doc5,
        op="clip.update",
        clip_id=i5["clip_id"],
        params={"color": {"exposure": 0.4, "temperature": 20, "contrast": 20, "saturation": 15, "shadows": 30}},
    )
    _, t1 = export(doc5c, "c1", **hd)
    doc5o, _ = edit(
        doc5,
        op="clip.automation.set",
        clip_id=i5["clip_id"],
        param="opacity",
        points=[{"t": 0, "v": 1.0}, {"t": 10 * SEC, "v": 0.2}],
    )
    _, t2 = export(doc5o, "c2", **hd)
    RESULT["color_1080p_20s"] = {
        "plain_s": round(t0, 1), "lut_s": round(t1, 1), "opacity_keyframes_s": round(t2, 1),
        "lut_overhead_pct": round((t1 / t0 - 1) * 100), "opacity_overhead_pct": round((t2 / t0 - 1) * 100),
    }  # fmt: skip
    print("Color 1080p:", RESULT["color_1080p_20s"])
    de = delta_e(np.array([[200, 120, 80]]), np.array([[200, 120, 80]]))
    del de
    (ROOT / "temp" / "bench_phase5.json").write_text(json.dumps(RESULT, indent=2, ensure_ascii=False), encoding="utf-8")


def export_music_only(doc):
    plan = build_plan(doc, settings())
    t = time.perf_counter()
    report = run_export(plan, TMP / "exp", TMP / "tmp", "duck")
    return report, time.perf_counter() - t


if __name__ == "__main__":
    main()
