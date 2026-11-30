"""Benchmark de la edición asistida por IA de punta a punta con ~10 minutos de habla sintética es-MX de verdad conocida.

Repite N veces el audio con muletillas, repeticiones, falso arranque y pausas de duración conocida (tts.make_messy),
y mide por la API real del backend: análisis (voz + silencio + detectores + modelo de lenguaje + resumen), aplicación
del plan, renderizado de la versión de revisión y calidad del resultado frente a la verdad conocida.

Uso:  .\\.venv\\Scripts\\python.exe scripts\\bench_ai.py [repeticiones=24]
Resultados en temp\\bench_ai.json y en pantalla (alimenta docs/RENDIMIENTO.md).
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
sys.path.insert(0, str(ROOT / "tests" / "python"))

import tts  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from vedit_ai.asr import engine as asr_engine  # noqa: E402
from vedit_backend.app import TOKEN_HEADER, create_app  # noqa: E402
from vedit_backend.settings import Settings  # noqa: E402
from vedit_core.capabilities import CapabilityRegistry  # noqa: E402
from vedit_engine.media import ffmpeg  # noqa: E402

H = {TOKEN_HEADER: "t"}
SEC = 705_600_000


def build_media(repeats: int) -> tuple[Path, list[dict], str]:
    """MP4 negro + audio con `repeats` copias del bloque con defectos; devuelve (mp4, tramos, texto esperado)."""
    out = ROOT / "tests" / "fixtures" / "generated" / "speech"
    out.mkdir(parents=True, exist_ok=True)
    wav, meta = out / "messy.wav", out / "messy.json"
    if not (wav.exists() and meta.exists()):
        _, spans = tts.make_messy(wav)
        meta.write_text(json.dumps(spans, ensure_ascii=False), encoding="utf-8")
    spans = json.loads(meta.read_text(encoding="utf-8"))
    block = spans[-1]["end"]
    samples, sr = tts._read_wav(wav)
    import numpy as np

    big = out / f"messy_x{repeats}.wav"
    if not big.exists():
        tts._write_wav(big, np.tile(samples, repeats), sr)
    mp4 = out / f"messy_x{repeats}.mp4"
    if not mp4.exists():
        total = block * repeats
        subprocess.run(
            [
                str(ffmpeg.find_ffmpeg().ffmpeg),
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=640x360:r=30",
                "-i",
                str(big),
                "-t",
                f"{total:.3f}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(mp4),
            ],
            check=True,
        )
    all_spans = [
        {**s, "start": s["start"] + i * block, "end": s["end"] + i * block} for i in range(repeats) for s in spans
    ]
    kept = " ".join(s["text"] for s in all_spans if s["kind"] == "k")
    return mp4, all_spans, kept


def overlap(a, b):
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def wait(client, job_id, timeout=3600):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        job = next(j for j in client.get("/api/jobs?all=true", headers=H).json()["jobs"] if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.5)
    raise TimeoutError


def main() -> None:
    repeats = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    mp4, spans, kept_text = build_media(repeats)
    duration = spans[-1]["end"]
    print(f"Medio: {duration / 60:.1f} min ({repeats} bloques) · {len(kept_text.split())} palabras que deben quedar\n")
    data = Path(tempfile.mkdtemp(prefix="bench_ai_", dir=ROOT / "temp"))
    app = create_app(Settings(token="t", data_dir=data, models_dir=ROOT / "models"), registry=CapabilityRegistry())
    result: dict = {"audio_s": round(duration, 1), "repeats": repeats}
    with TestClient(app) as c:
        c.post("/api/projects", json={"name": "Benchmark IA"}, headers=H)
        media_id = c.post("/api/project/media/import", json={"paths": [str(mp4)]}, headers=H).json()["imported"][0][
            "id"
        ]
        time.sleep(1)
        c.post("/api/project/edit", json={"op": "clip.add", "media_id": media_id, "start": 0}, headers=H)

        t0 = time.perf_counter()
        job = wait(
            c,
            c.post(
                "/api/ai/analyze",
                json={"media_id": media_id, "options": {"use_llm": True}, "insights": True},
                headers=H,
            ).json()["id"],
        )
        assert job["status"] == "done", job["error"]
        result["analysis_s"] = round(time.perf_counter() - t0, 1)
        result["timings"] = job["result"]["timings"]
        plan = c.get(f"/api/ai/plans/{job['result']['plan_id']}", headers=H).json()
        result["llm"] = plan["analysis"]["llm"]
        result["asr"] = {k: plan["analysis"]["asr"].get(k) for k in ("model_id", "device", "cached")} | {
            "realtime_factor": (plan["analysis"]["asr"].get("stats") or {}).get("realtime_factor")
        }
        ops = [(o["source_ref"]["start"] / SEC, o["source_ref"]["end"] / SEC, o) for o in plan["operations"]]
        result["operations"] = len(ops)
        result["summary"] = plan["analysis"]["summary"]
        result["insights_topics"] = len(plan["insights"].get("topics", []))

        # Recall / precisión frente a la verdad
        x = [s for s in spans if s["kind"] == "x"]
        hit = sum(
            1
            for s in x
            if (best := max(ops, key=lambda o: overlap((o[0], o[1]), (s["start"], s["end"])), default=None))
            and overlap((best[0], best[1]), (s["start"], s["end"])) >= 0.7 * (s["end"] - s["start"])
        )
        lost = 0.0
        for s in (s for s in spans if s["kind"] == "k"):
            lost += sum(overlap((o[0], o[1]), (s["start"], s["end"])) for o in ops)
        kept_total = sum(s["end"] - s["start"] for s in spans if s["kind"] == "k")
        result["recall"] = {"found": hit, "expected": len(x)}
        result["kept_speech_lost_s"] = round(lost, 2)
        result["kept_speech_s"] = round(kept_total, 1)
        print(
            f"Análisis: {result['analysis_s']} s · {len(ops)} cambios · recall {hit}/{len(x)} · voz conservada perdida {lost:.2f} s de {kept_total:.0f} s"
        )

        # Aplicar
        ids = [o["id"] for o in plan["operations"]]
        c.patch(f"/api/ai/plans/{plan['id']}/status", json={"statuses": {i: "accepted" for i in ids}}, headers=H)
        t = time.perf_counter()
        applied = c.post(f"/api/ai/plans/{plan['id']}/apply", json={}, headers=H).json()
        result["apply_s"] = round(time.perf_counter() - t, 2)
        result["applied"] = applied
        c.post("/api/project/undo", headers=H)

        # Versión de revisión renderizada (sobre el estado deshecho: no toca el proyecto)
        t = time.perf_counter()
        rjob = wait(c, c.post(f"/api/ai/plans/{plan['id']}/review-render", json={}, headers=H).json()["id"])
        assert rjob["status"] == "done", rjob["error"]
        result["review_render_s"] = round(time.perf_counter() - t, 1)
        out = Path(rjob["result"]["path"])
        probe = subprocess.run(
            [
                str(ffmpeg.find_ffmpeg().ffprobe),
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                str(out),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        result["review_duration_s"] = round(float(probe.stdout.strip()), 1)

        # Qué se oye en el resultado
        model = ROOT / "models" / "whisper" / "whisper-large-v3-turbo"
        t = time.perf_counter()
        res = asr_engine.transcribe(
            model_dir=model,
            ffmpeg=ffmpeg.find_ffmpeg().ffmpeg,
            media_path=out,
            temp_dir=ROOT / "temp",
            profile="es-MX",
            device="cuda",
        )
        heard = " ".join(s["text"] for s in res["segments"])
        result["verify_transcribe_s"] = round(time.perf_counter() - t, 1)
        result["wer_of_result"] = round(tts.wer(kept_text, heard), 4)
        print(
            f"Aplicar: {result['apply_s']} s · revisión renderizada en {result['review_render_s']} s · WER del resultado {result['wer_of_result']}"
        )
    (ROOT / "temp" / "bench_ai.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
