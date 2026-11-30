"""Exportación por GPU Intel (Quick Sync) y AMD (AMF), ADR-0017 / C7: se prueban codificando al arrancar, solo se
ofrecen si funcionan y, si fallan al exportar, se repite por CPU.

En el equipo de desarrollo (Ryzen 5 2600 sin gráfica integrada y GTX 1080) ninguno de los dos funciona: eso permite
comprobar con un fallo real que no se ofrecen y que la exportación vuelve a la CPU. Que codifiquen bien en una gráfica
Intel o AMD de verdad no se puede comprobar aquí."""

import re
import subprocess
import time

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC, edit, make_doc, stream_info

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_backend.workspace import Workspace
from vedit_core.capabilities import Capability, CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine import capabilities as engine_caps
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings
from vedit_engine.render.profiles import CPU_FALLBACK, HW_ENCODERS, check_size, encoder_args

NEW = ("h264_qsv", "hevc_qsv", "h264_amf", "hevc_amf")
TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}


def _args(enc, quality="medium", kbps=None):
    return encoder_args(ExportSettings(1280, 720, None, enc, quality, "contain", bitrate_kbps=kbps))


def test_quality_and_bitrate_use_the_mode_each_gpu_supports():
    qsv = _args("h264_qsv")
    assert qsv[:4] == ["-c:v", "h264_qsv", "-pix_fmt", "nv12"]  # QSV no admite yuv420p
    assert qsv[qsv.index("-global_quality") + 1] == "24" and "-b:v" not in qsv
    assert "-global_quality" not in _args("hevc_qsv", kbps=8000) and "8000k" in _args("hevc_qsv", kbps=8000)
    amf = _args("h264_amf", "high")
    assert amf[amf.index("-rc") + 1] == "cqp" and amf[amf.index("-qp_i") + 1] == "20"
    assert _args("hevc_amf", kbps=6000)[_args("hevc_amf", kbps=6000).index("-rc") + 1] == "vbr_peak"
    for enc in ("hevc_qsv", "hevc_amf"):
        assert ["-tag:v", "hvc1"] == _args(enc)[_args(enc).index("-tag:v") : _args(enc).index("-tag:v") + 2]


def test_each_gpu_encoder_falls_back_to_the_cpu_encoder_of_its_codec():
    assert set(HW_ENCODERS) == set(CPU_FALLBACK)
    assert [CPU_FALLBACK[e] for e in NEW] == ["libx264", "libx265", "libx264", "libx265"]
    assert all(e in engine_caps.VIDEO_ENCODERS for e in NEW)  # todos pasan la prueba del arranque


def test_h264_on_any_gpu_is_limited_to_4096_px():
    for enc in ("h264_qsv", "h264_amf", "h264_nvenc"):
        with pytest.raises(VeditError) as exc:
            check_size(4352, 2448, enc)
        assert "por GPU" in exc.value.user_message
    check_size(4352, 2448, "hevc_qsv")  # H.265 sí


@pytest.mark.integration
@pytest.mark.parametrize("enc", NEW)
def test_every_option_we_pass_exists_in_our_ffmpeg(enc):
    """Sin la gráfica no se puede codificar, pero sí comprobar que FFmpeg 8 conoce cada opción y cada valor con nombre."""
    assert enc in ffmpeg.encoders()
    help_text = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffmpeg), "-hide_banner", "-h", f"encoder={enc}"], capture_output=True, text=True
    ).stdout
    generic = {"-c:v", "-pix_fmt", "-b:v", "-maxrate", "-bufsize", "-global_quality", "-profile:v", "-tag:v",
               "-colorspace", "-color_primaries", "-color_trc"}  # fmt: skip
    pix = re.search(r"Supported pixel formats: (.+)", help_text).group(1).split()
    for args in (_args(enc), _args(enc, kbps=8000), engine_caps.PROBE_ARGS[enc]):
        for opt, value in zip(args, args[1:], strict=False):
            if not opt.startswith("-"):
                continue
            if opt == "-pix_fmt":
                assert value in pix, (enc, value)
            elif opt not in generic:
                assert re.search(rf"^\s+{re.escape(opt)}\s", help_text, re.M), (enc, opt)
                if not value.lstrip("-").isdigit():  # valor con nombre (balanced, cqp, medium…)
                    assert re.search(rf"^\s+{re.escape(value)}\s+-?\d", help_text, re.M), (enc, opt, value)
        if "-profile:v" in args:
            assert re.search(rf"^\s+{args[args.index('-profile:v') + 1]}\s+\d", help_text, re.M)


def test_a_gpu_encoder_that_fails_its_probe_says_why_in_plain_words(monkeypatch):
    monkeypatch.setattr(engine_caps.ffmpeg, "encoders", lambda: frozenset({"h264_qsv", "h264_amf", "libx264"}))
    monkeypatch.setattr(engine_caps.ffmpeg, "find_ffmpeg", lambda: type("T", (), {"ffmpeg": "ffmpeg.exe"})())
    monkeypatch.setattr(engine_caps.ffmpeg, "version", lambda: "test")
    monkeypatch.setattr(engine_caps.ffmpeg, "hwaccels", lambda: [])
    monkeypatch.setattr(engine_caps.ffmpeg, "filters", lambda: frozenset())
    seen = {}

    def probe(name, audio=False, seconds=1.0, extra=None):
        seen[name] = (seconds, extra)
        return (name == "libx264", "Error while opening encoder")

    monkeypatch.setattr(engine_caps.ffmpeg, "probe_encoder", probe)
    caps = {c.id: c for c in engine_caps.ffmpeg_capabilities() if c.id.startswith("encoder.")}
    assert caps["encoder.h264_qsv"].status == "disabled"
    assert caps["encoder.h264_qsv"].reason.startswith("Necesita un procesador Intel")
    assert "Error while opening encoder" in caps["encoder.h264_qsv"].reason
    assert caps["encoder.h264_amf"].reason.startswith("Necesita una gráfica AMD")
    assert seen["h264_qsv"] == (1.0, engine_caps.PROBE_ARGS["h264_qsv"])  # mismo control de calidad que al exportar
    assert seen["libx264"][0] == 0.2


def _registry(available: set[str]):
    def caps():
        for enc in NEW:
            yield Capability(f"encoder.{enc}", "M18", enc, "available" if enc in available else "disabled", reason="no")

    registry = CapabilityRegistry()
    registry.register("gpu", "M18", caps)
    return registry


@pytest.mark.integration
def test_intel_and_amd_are_offered_only_where_they_work(tmp_path):
    for available, expected in ((set(), []), ({"h264_qsv", "hevc_amf"}, ["h264_qsv", "hevc_amf"])):
        app = create_app(Settings(token=TOKEN, data_dir=tmp_path / f"d{len(available)}"), registry=_registry(available))
        with TestClient(app) as c:
            options = c.get("/api/export/options", headers=H).json()
            mp4 = next(f for f in options["containers"] if f["id"] == "mp4")
            assert [x["id"] for x in mp4["codecs"] if x["id"] in NEW] == expected
            assert [x["id"] for x in options["encoders"] if x["id"] in NEW] == expected
            assert {"h264_nvenc", "libx264"} <= {x["id"] for x in mp4["codecs"]}  # lo demás, como antes


def test_a_gpu_export_reserves_the_gpu_in_the_queue():
    for enc in NEW:
        assert Workspace._export_resources(ExportSettings(1280, 720, None, enc, "low", "contain")) == {
            "cpu_heavy": 1,
            "gpu": 1,
        }


def _qsv_works() -> bool:
    return (
        "h264_qsv" in ffmpeg.encoders()
        and ffmpeg.probe_encoder("h264_qsv", extra=engine_caps.PROBE_ARGS["h264_qsv"])[0]
    )


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


@pytest.mark.integration
@pytest.mark.skipif(_qsv_works(), reason="Quick Sync funciona en este equipo: no hay fallo real que provocar")
def test_when_quick_sync_fails_the_export_is_redone_on_the_cpu(client, media_files):
    """Sin gráfica Intel, h264_qsv falla de verdad al abrir el codificador: el trabajo se repite con libx264."""
    ws = client.app.state.workspace
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=SEC)
    settings = ExportSettings(320, 240, None, "h264_qsv", "low", "contain")
    job = ws.queue.submit("render.export", {"document": doc, "settings": settings.to_dict(), "name": "qsv"},
                          resources={"cpu_heavy": 1, "gpu": 1})  # fmt: skip
    deadline = time.monotonic() + 240
    while (done := ws.queue.get(job["id"]))["status"] not in ("done", "failed", "cancelled"):
        assert time.monotonic() < deadline
        time.sleep(0.25)
    assert done["status"] == "done", done["error"]
    result = done["result"]
    assert result["fallback"]["from"] == "h264_qsv" and result["fallback"]["to"] == "libx264"
    assert result["settings"]["encoder"] == "libx264"
    video = next(s for s in stream_info(result["path"])["streams"] if s["codec_type"] == "video")
    assert video["codec_name"] == "h264"
