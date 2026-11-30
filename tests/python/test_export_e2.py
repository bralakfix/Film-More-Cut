"""Exportación E2: matriz de formatos (qué admite cada uno), prueba real de cada codificador y vuelta a la CPU si la GPU
(NVENC) falla al codificar. El fallo de NVENC es real: H.264 por NVENC no admite más de 4096 px por lado."""

import time

import pytest
from fastapi.testclient import TestClient
from timeline_helpers import SEC, edit, make_doc, stream_info

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_core.capabilities import Capability, CapabilityRegistry
from vedit_core.errors import VeditError
from vedit_engine import capabilities as engine_caps
from vedit_engine.media import ffmpeg
from vedit_engine.render import ExportSettings, build_plan, run_export
from vedit_engine.render.profiles import (
    ALL_CODECS,
    AUDIO_ENCODERS,
    CODEC_NAMES,
    CONTAINERS,
    CPU_FALLBACK,
    ENCODER_LABELS,
)

BASE = {"id": "t", "width": 320, "height": 240, "encoder": "h264_nvenc", "quality": "low", "fit": "contain"}
TOKEN = "t0k3n"
H = {TOKEN_HEADER: TOKEN}


# ---- Matriz de formatos ---------------------------------------------------------------------------------------------------


def test_every_codec_of_the_matrix_is_named_checked_and_probed():
    assert set(ALL_CODECS) <= set(ENCODER_LABELS) and set(ALL_CODECS) <= set(CODEC_NAMES)
    assert set(ALL_CODECS) <= set(engine_caps.VIDEO_ENCODERS)  # cada códec que se ofrece se prueba al arrancar
    assert set(AUDIO_ENCODERS) <= set(engine_caps.AUDIO_ENCODERS)
    for cpu in CPU_FALLBACK.values():
        assert cpu in ALL_CODECS and not cpu.endswith("_nvenc")
    for spec in CONTAINERS.values():  # sin imagen no hay códec de vídeo; con imagen, al menos uno
        assert (spec["kind"] == "audio") == (not spec["codecs"])


@pytest.mark.parametrize(
    "overrides,code",
    [
        ({"container": "webm", "encoder": "libx264"}, "export.bad_combination"),
        ({"container": "gif", "encoder": "h264_nvenc"}, "export.bad_combination"),
        ({"container": "mp4", "encoder": "libvpx-vp9"}, "export.bad_combination"),
        ({"container": "mp4", "encoder": "av1_nvenc"}, "export.bad_encoder"),  # no se ofrece (la GTX 1080 no hace AV1)
        ({"container": "mp4", "encoder": "prores_ks"}, "export.bad_combination"),  # ProRes solo en MOV
        ({"container": "webm", "chapters": True}, "export.bad_chapters"),
        ({"container": "gif", "subtitles": "track"}, "export.bad_subtitles"),
        ({"container": "wav", "subtitles": "burn"}, "export.bad_subtitles"),
    ],
)
def test_combinations_the_format_does_not_allow_are_refused(overrides, code):
    with pytest.raises(VeditError) as exc:
        ExportSettings.from_profile(BASE, **overrides)
    assert exc.value.code == code


def test_the_encoder_always_belongs_to_the_format():
    """El codificador del perfil se cambia por el del formato: un MP3 no reserva la GPU y un WebM es VP9."""
    assert ExportSettings.from_profile(BASE, container="mp3").encoder == ""
    assert ExportSettings.from_profile(BASE, container="webm").encoder == "libvpx-vp9"
    assert ExportSettings.from_profile(BASE, container="gif").encoder == "gif"
    assert ExportSettings.from_profile(BASE, container="mkv").encoder == "h264_nvenc"
    assert ExportSettings(320, 240, None, "hevc_nvenc", "low", "contain", container="wav").encoder == ""  # también sin perfil


# ---- Prueba de los codificadores ------------------------------------------------------------------------------------------


@pytest.mark.integration
def test_every_encoder_is_probed_by_really_encoding():
    caps = {c.id: c for c in engine_caps.ffmpeg_capabilities()}
    for name in [*ALL_CODECS, *AUDIO_ENCODERS]:
        assert f"encoder.{name}" in caps, name
    for name in ("libx264", "libx265", "libvpx-vp9", "gif", "aac", "libopus", "pcm_s16le", "flac", "libmp3lame"):
        assert caps[f"encoder.{name}"].status == "available", (name, caps[f"encoder.{name}"].reason)
    ok, why = ffmpeg.probe_encoder("no_existe_este_codificador", seconds=0.2)
    assert not ok and why  # un fallo trae su motivo


# ---- Vuelta a la CPU si NVENC falla ---------------------------------------------------------------------------------------


def _nvenc_works() -> bool:
    return "h264_nvenc" in ffmpeg.encoders() and ffmpeg.probe_encoder("h264_nvenc")[0]


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=CapabilityRegistry())
    with TestClient(app) as c:
        yield c


def _wait(ws, job_id, timeout=240):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = ws.queue.get(job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.25)
    raise TimeoutError(job_id)


@pytest.mark.integration
@pytest.mark.skipif(not _nvenc_works(), reason="NVENC no funciona en este equipo")
def test_when_nvenc_fails_the_export_is_redone_on_the_cpu(client, media_files, tmp_path):
    """4352×2448 en H.264 por NVENC falla de verdad en la GPU (límite de 4096 px). La validación lo impide desde la
    ventana; aquí se encola directamente para provocar el fallo real y comprobar que el trabajo se repite por CPU."""
    ws = client.app.state.workspace
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=SEC)
    settings = ExportSettings(4352, 2448, None, "h264_nvenc", "low", "contain")
    job = ws.queue.submit("render.export", {"document": doc, "settings": settings.to_dict(), "name": "gpu caida"},
                          resources={"cpu_heavy": 1, "gpu": 1})  # fmt: skip
    done = _wait(ws, job["id"])
    assert done["status"] == "done", done["error"]
    result = done["result"]
    assert result["ok"] and result["fallback"]["from"] == "h264_nvenc" and result["fallback"]["to"] == "libx264"
    assert "Error while opening encoder" in result["fallback"]["reason"]  # la causa, no «Nothing was written…»
    assert result["settings"]["encoder"] == "libx264"
    video = next(s for s in stream_info(result["path"])["streams"] if s["codec_type"] == "video")
    assert (video["codec_name"], video["width"], video["height"]) == ("h264", 4352, 2448)


@pytest.mark.integration
def test_a_cpu_failure_is_not_retried(client, media_files):
    """Si falla un codificador por CPU no hay a dónde volver: el trabajo falla con su causa, sin repetirse."""
    ws = client.app.state.workspace
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=SEC)
    settings = ExportSettings(321, 240, None, "libx264", "low", "contain")  # impar: libx264 en 4:2:0 no lo acepta
    job = ws.queue.submit("render.export", {"document": doc, "settings": settings.to_dict(), "name": "cpu"},
                          resources={"cpu_heavy": 2})  # fmt: skip
    done = _wait(ws, job["id"])
    assert done["status"] == "failed" and done["error"]["code"] == "ffmpeg.failed"
    assert "CPU" not in done["error"]["user_message"]  # no se intentó otra vez


def test_a_normal_export_reports_no_fallback(media_files, tmp_path):
    doc, ids = make_doc(media_files, ["sync.mp4"])
    doc, _ = edit(doc, op="clip.add", media_id=ids["sync.mp4"], start=0, duration=SEC)
    report = run_export(build_plan(doc, ExportSettings(320, 240, None, "libx264", "low", "contain")), tmp_path, tmp_path / "t", "x")
    assert report["ok"] and "fallback" not in report  # solo el trabajo de la cola lo añade (None si no hizo falta)


# ---- API: la ventana se dibuja con la matriz y no ofrece lo que no funciona -------------------------------------------------


def _broken_opus():
    yield Capability("encoder.libopus", "M18", "Opus", "disabled", reason="Compilado pero no utilizable: prueba")


@pytest.mark.integration
def test_the_api_exposes_the_matrix_and_blocks_formats_that_do_not_work(tmp_path, media_files):
    registry = CapabilityRegistry()
    registry.register("rotos", "M18", _broken_opus)
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path / "data"), registry=registry)
    with TestClient(app) as c:
        options = c.get("/api/export/options", headers=H).json()
        formats = {f["id"]: f for f in options["containers"]}
        assert [x["id"] for x in formats["webm"]["codecs"]] == ["libvpx-vp9"]
        assert [x["id"] for x in formats["mp4"]["codecs"]] == ["libx264", "libx265", "h264_nvenc", "hevc_nvenc"]
        assert formats["mp3"]["codecs"] == [] and not formats["gif"]["subtitle_track"] and formats["mkv"]["chapters"]
        assert not formats["webm"]["available"] and "prueba" in formats["webm"]["reason"]  # sin Opus no hay WebM
        assert formats["mp4"]["available"]  # lo que no se probó no se bloquea
        c.post("/api/projects", json={"name": "E2"}, headers=H)
        (m,) = c.post("/api/project/media/import", json={"paths": [str(media_files["sync.mp4"])]}, headers=H).json()["imported"]
        c.post("/api/project/edit", json={"op": "clip.add", "media_id": m["id"], "start": 0, "duration": SEC}, headers=H)
        r = c.post("/api/project/export", json={"profile_id": "review-540p", "container": "webm"}, headers=H)
        assert r.status_code == 400 and r.json()["code"] == "export.format_unavailable"
        r = c.post("/api/project/export", json={"profile_id": "review-540p", "container": "webm", "encoder": "libx264"},
                   headers=H)  # fmt: skip
        assert r.json()["code"] in ("export.format_unavailable", "export.bad_combination")
        assert not [j for j in c.get("/api/jobs", headers=H).json()["jobs"] if j["type"] == "render.export"]
