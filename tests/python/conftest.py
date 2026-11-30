import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

import make_fixtures  # noqa: E402


@pytest.fixture(scope="session")
def media_files() -> dict[str, Path]:
    """Medios de prueba generados con FFmpeg (se crean una vez y se reutilizan)."""
    return make_fixtures.build()


@pytest.fixture(scope="session")
def fixture_specs() -> dict[str, "make_fixtures.Fixture"]:
    return {f.name: f for f in make_fixtures.FIXTURES}


@pytest.fixture(scope="session")
def speech_files() -> dict[str, Path]:
    """Voz sintética en español de México (SAPI «Sabina») con texto conocido, más silencio, ruido y voz con ruido.
    Si la voz no está instalada en este Windows, las pruebas que la usan se omiten."""
    import subprocess

    import tts

    from vedit_engine.media.ffmpeg import find_ffmpeg

    if tts.VOICE_ES_MX not in tts.available_voices():
        pytest.skip(f"La voz «{tts.VOICE_ES_MX}» no está instalada en este Windows")
    out = make_fixtures.OUT / "speech"
    out.mkdir(parents=True, exist_ok=True)
    wav = out / "speech_es.wav"
    if not wav.exists():
        tts.speak(tts.TEXT_ES, wav)
    files = {"wav": wav}
    mp4 = out / "speech_es.mp4"
    if not mp4.exists():
        subprocess.run(
            [
                str(find_ffmpeg().ffmpeg),
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=320x240:r=30",
                "-i",
                str(wav),
                "-shortest",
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
    files["mp4"] = mp4
    files["silence"] = (
        tts.make_silence(out / "silence.wav") if not (out / "silence.wav").exists() else out / "silence.wav"
    )
    files["noise"] = tts.make_noise(out / "noise.wav") if not (out / "noise.wav").exists() else out / "noise.wav"
    noisy = out / "speech_noisy.wav"
    files["noisy"] = noisy if noisy.exists() else tts.add_noise(wav, noisy, snr_db=10)
    return files


@pytest.fixture(scope="session")
def messy_files(speech_files) -> dict:
    """Habla con muletillas, repeticiones, un falso arranque y pausas de duración CONOCIDA (ver tts.make_messy).
    Devuelve rutas y los tramos {kind: s|k|x, text, start, end} en segundos."""
    import subprocess

    import tts

    from vedit_engine.media.ffmpeg import find_ffmpeg

    out = make_fixtures.OUT / "speech"
    wav, meta = out / "messy.wav", out / "messy.json"
    if not (wav.exists() and meta.exists()):
        _, spans = tts.make_messy(wav)
        meta.write_text(json.dumps(spans, ensure_ascii=False), encoding="utf-8")
    spans = json.loads(meta.read_text(encoding="utf-8"))
    mp4 = out / "messy.mp4"
    if not mp4.exists():
        subprocess.run(
            [
                str(find_ffmpeg().ffmpeg),
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=320x240:r=30",
                "-i",
                str(wav),
                "-t",
                f"{spans[-1]['end']:.3f}",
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
    kept = " ".join(s["text"] for s in spans if s["kind"] == "k")
    return {"wav": wav, "mp4": mp4, "spans": spans, "kept_text": kept, "duration": spans[-1]["end"]}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def timebase_cases() -> dict:
    return json.loads((ROOT / "tests" / "fixtures" / "timebase_cases.json").read_text(encoding="utf-8"))
