"""Gestor de modelos: autorización, descarga con reanudación, integridad, cancelación y desinstalación.

Se prueba contra un servidor HTTP local (sin red externa) que admite Range y puede cortar conexiones.
"""

import hashlib
import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from vedit_ai.models import ModelManager
from vedit_ai.models.manager import MODEL_ENTRYPOINTS
from vedit_core.errors import VeditError

FILES = {"config.json": b'{"a": 1}' * 50, "model.bin": bytes(range(256)) * 4000, "tokenizer.json": b"tok" * 3000}


class Handler(BaseHTTPRequestHandler):
    served: dict[str, bytes] = {}
    requests: list[tuple[str, str | None]] = []
    cut_after: dict[str, int] = {}

    def log_message(self, *_a):
        pass

    def do_GET(self):
        name = self.path.rsplit("/", 1)[-1]
        data = self.served.get(name)
        if data is None:
            self.send_error(404)
            return
        rng = self.headers.get("Range")
        Handler.requests.append((name, rng))
        start = int(rng.split("=")[1].rstrip("-")) if rng else 0
        body = data[start:]
        self.send_response(206 if rng else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        limit = Handler.cut_after.pop(name, None)
        if limit is not None:
            self.wfile.write(body[:limit])
            self.wfile.flush()
            self.connection.close()  # corte a mitad: el cliente verá una lectura incompleta
            return
        self.wfile.write(body)


@pytest.fixture
def server():
    Handler.served = dict(FILES)
    Handler.requests = []
    Handler.cut_after = {}
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def make_manager(tmp_path: Path, base: str, free=lambda _p: 10 * 2**30) -> ModelManager:
    registry = {
        "schema_version": 1,
        "models": [
            {
                "id": "test-model",
                "kind": "asr",
                "name": "Modelo de prueba",
                "license": "MIT",
                "devices": ["cpu"],
                "source": {"type": "huggingface", "repo": "x/y", "revision": "a" * 40},
                "files": [
                    {"name": n, "size": len(d), "sha256": hashlib.sha256(d).hexdigest()} for n, d in FILES.items()
                ],
                "download_bytes": sum(len(d) for d in FILES.values()),
            }
        ],
    }
    reg = tmp_path / "models.json"
    reg.write_text(json.dumps(registry), encoding="utf-8")
    return ModelManager(reg, tmp_path / "models", url_for=lambda m, f: f"{base}/{f['name']}", free=free)


def auth(mgr: ModelManager, **over):
    m = mgr.model("test-model")
    return {"accept_license": True, "accept_bytes": m["download_bytes"], **over}


def test_download_requires_license_and_exact_size(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    for bad in ({"accept_license": False}, {"accept_bytes": 1}, {"accept_bytes": 0}):
        with pytest.raises(VeditError) as exc:
            mgr.download("test-model", **auth(mgr, **bad))
        assert exc.value.code == "models.not_authorized" and "MIT" in exc.value.user_message
    assert Handler.requests == [], "sin autorización no debe haber ninguna petición de red"
    assert mgr.status("test-model")["state"] == "not_installed"


def test_successful_download_installs_and_reports_progress(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    seen: list[float] = []
    status = mgr.download("test-model", **auth(mgr), progress=seen.append)
    assert status["state"] == "installed"
    assert seen == sorted(seen) and seen[-1] == 1.0
    d = mgr.path("test-model")
    assert {p.name for p in d.iterdir()} == set(FILES) | {"install.json"}
    assert (d / "model.bin").read_bytes() == FILES["model.bin"]
    assert not d.with_name(d.name + ".partial").exists()
    assert mgr.installed_ids("asr") == ["test-model"]
    assert mgr.verify("test-model") == {"ok": True, "problems": []}


def test_already_installed_does_not_redownload(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    mgr.download("test-model", **auth(mgr))
    n = len(Handler.requests)
    mgr.download("test-model", **auth(mgr))
    assert len(Handler.requests) == n


def test_interrupted_download_resumes_with_range(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    Handler.cut_after["model.bin"] = 300_000
    with pytest.raises(VeditError) as exc:
        mgr.download("test-model", **auth(mgr))
    assert exc.value.code in ("models.network", "models.incomplete")
    assert mgr.status("test-model")["state"] == "partial"
    part = mgr.install_dir("test-model").with_name("test-model.partial") / "model.bin.part"
    assert 0 < part.stat().st_size < len(FILES["model.bin"])

    Handler.requests.clear()
    mgr.download("test-model", **auth(mgr))
    ranged = [r for r in Handler.requests if r[0] == "model.bin"]
    assert ranged and ranged[0][1] is not None and ranged[0][1].startswith("bytes="), "debe reanudar con Range"
    assert mgr.status("test-model")["state"] == "installed"
    assert (mgr.path("test-model") / "model.bin").read_bytes() == FILES["model.bin"]


def test_corrupted_content_is_rejected_and_not_installed(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    Handler.served["model.bin"] = b"\x00" * len(FILES["model.bin"])  # mismo tamaño, contenido distinto
    with pytest.raises(VeditError) as exc:
        mgr.download("test-model", **auth(mgr))
    assert exc.value.code == "models.integrity"
    assert mgr.status("test-model")["state"] != "installed"
    with pytest.raises(VeditError) as exc2:
        mgr.path("test-model")
    assert exc2.value.code == "models.not_installed"


def test_truncated_server_file_is_detected(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    Handler.served["model.bin"] = FILES["model.bin"][:1000]
    with pytest.raises(VeditError) as exc:
        mgr.download("test-model", **auth(mgr))
    assert exc.value.code in ("models.incomplete", "models.network")


def test_cancel_keeps_partial_and_stops(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    calls = [0]

    def check():
        calls[0] += 1
        if calls[0] > 2:
            raise RuntimeError("cancelado")

    with pytest.raises(RuntimeError):
        mgr.download("test-model", **auth(mgr), check_cancel=check)
    assert mgr.status("test-model")["state"] in ("partial", "not_installed")
    assert mgr.status("test-model")["state"] != "installed"


def test_no_network_gives_clear_error(tmp_path):
    mgr = make_manager(tmp_path, "http://127.0.0.1:9")  # puerto cerrado
    with pytest.raises(VeditError) as exc:
        mgr.download("test-model", **auth(mgr))
    assert exc.value.code == "models.network" and "conexión" in exc.value.user_message


def test_insufficient_space_rejected_before_downloading(tmp_path, server):
    mgr = make_manager(tmp_path, server, free=lambda _p: 100)
    with pytest.raises(VeditError) as exc:
        mgr.download("test-model", **auth(mgr))
    assert exc.value.code == "models.no_space" and Handler.requests == []


def test_verify_detects_tampering_and_missing_files(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    mgr.download("test-model", **auth(mgr))
    d = mgr.path("test-model")
    data = bytearray((d / "model.bin").read_bytes())
    data[10] ^= 0xFF
    (d / "model.bin").write_bytes(bytes(data))
    report = mgr.verify("test-model")
    assert not report["ok"] and "hash" in report["problems"][0]
    (d / "tokenizer.json").unlink()
    assert mgr.status("test-model")["state"] == "corrupt"
    assert "tokenizer.json" in mgr.status("test-model")["reason"]


def test_uninstall_and_unknown_model(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    mgr.download("test-model", **auth(mgr))
    mgr.uninstall("test-model")
    assert mgr.status("test-model")["state"] == "not_installed"
    assert not (tmp_path / "models" / "whisper" / "test-model").exists()
    with pytest.raises(VeditError) as exc:
        mgr.model("otro")
    assert exc.value.code == "models.unknown"


def test_real_catalog_is_valid_and_pinned(root):
    mgr = ModelManager(root / "config" / "models.json", root / "models")
    models = {m["id"]: m for m in mgr.list()}
    assert set(models) == {
        "whisper-small",
        "whisper-large-v3-turbo",
        "qwen3-8b-q4km",
        "qwen3-4b-q4km",
        "llama-cpp-b11641-cuda12",
        "yunet-2023mar",
        "deepfilternet3-0.5.6",
        "diarization-pyannote3-campplus",
        "nvidia-cuda12-libs",
        "llama-cpp-b11641-vulkan",
        "qwen3-1.7b-q4km",
    }
    for m in models.values():
        assert m["download_bytes"] == sum(f["size"] for f in m["files"])
        assert all(len(f["sha256"]) == 64 for f in m["files"])
    for mid in ("whisper-small", "whisper-large-v3-turbo"):
        assert models[mid]["license"] == "MIT" and len(models[mid]["source"]["revision"]) == 40
        assert any(f["name"] == "model.bin" for f in models[mid]["files"])
    for mid in ("qwen3-8b-q4km", "qwen3-4b-q4km"):
        assert models[mid]["kind"] == "llm" and models[mid]["license"] == "Apache-2.0"
        assert len(models[mid]["source"]["revision"]) == 40
        assert any(f["name"].endswith(".gguf") for f in models[mid]["files"])
    runtime = models["llama-cpp-b11641-cuda12"]
    assert runtime["kind"] == "runtime" and runtime["source"]["type"] == "url"
    assert all(
        f["url"].startswith("https://github.com/ggml-org/llama.cpp/releases/download/b11641/") for f in runtime["files"]
    )
    assert all(f["extract"] for f in runtime["files"])
    # Tamaños publicados en Hugging Face (model.bin + tokenizador + configuración).
    assert 480e6 < models["whisper-small"]["download_bytes"] < 500e6
    assert 1.6e9 < models["whisper-large-v3-turbo"]["download_bytes"] < 1.7e9
    assert 5.0e9 < models["qwen3-8b-q4km"]["download_bytes"] < 5.1e9
    assert 2.4e9 < models["qwen3-4b-q4km"]["download_bytes"] < 2.6e9
    assert 0.6e9 < runtime["download_bytes"] < 0.7e9
    # Fase 9b: tamaños y licencias verificados en las fuentes oficiales antes de descargar.
    assert models["yunet-2023mar"]["kind"] == "vision" and models["yunet-2023mar"]["license"] == "MIT"
    assert models["yunet-2023mar"]["download_bytes"] == 232_589
    dfn = models["deepfilternet3-0.5.6"]
    assert dfn["kind"] == "denoise" and "MIT" in dfn["license"] and "Apache-2.0" in dfn["license"]
    assert dfn["download_bytes"] == 26_912_256 and dfn["files"][0]["url"].startswith(
        "https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/"
    )
    dia = models["diarization-pyannote3-campplus"]
    assert dia["kind"] == "diarization" and dia["download_bytes"] == 6_958_444 + 28_281_164
    assert dia["files"][0].get("extract") and dia["verify_paths"] == [
        "sherpa-onnx-pyannote-segmentation-3-0/model.onnx"
    ]
    # ADR-0017 (C8): motor de CPU y Vulkan (sin CUDA) y el modelo pequeño; datos comprobados el 2026-11-04.
    vk = models["llama-cpp-b11641-vulkan"]
    assert vk["kind"] == "runtime" and vk["license"] == "MIT" and vk["download_bytes"] == 32_164_905
    assert vk["files"][0]["url"].startswith("https://github.com/ggml-org/llama.cpp/releases/download/b11641/")
    small = models["qwen3-1.7b-q4km"]
    assert small["kind"] == "llm" and small["license"] == "Apache-2.0" and small["download_bytes"] == 1_107_409_472 + 11_544
    assert len(small["source"]["revision"]) == 40
    # ADR-0017: las DLL de NVIDIA, aparte del instalador; tamaños y SHA-256 de PyPI comprobados el 2026-11-03.
    cuda = models["nvidia-cuda12-libs"]
    assert cuda["kind"] == "gpu" and cuda["download_bytes"] == 1_372_639_935 and "NVIDIA" in cuda["license"]
    assert all(f["extract"] and f["name"].endswith(".whl") for f in cuda["files"])
    assert all(f["url"].startswith("https://files.pythonhosted.org/packages/") for f in cuda["files"])
    for mid in ("yunet-2023mar", "deepfilternet3-0.5.6", "diarization-pyannote3-campplus"):
        assert models[mid]["source"]["type"] == "url" and all(
            f["url"].startswith("https://") for f in models[mid]["files"]
        )


def _zip_registry(
    tmp_path: Path, base: str, archive: bytes, verify_paths: list[str], sub: str = "a", name: str = "pack.zip"
) -> ModelManager:
    Handler.served[name] = archive
    registry = {
        "schema_version": 1,
        "models": [
            {
                "id": "rt",
                "kind": "runtime",
                "name": "Runtime de prueba",
                "license": "MIT",
                "devices": ["cpu"],
                "source": {"type": "url", "revision": "v1"},
                "verify_paths": verify_paths,
                "files": [
                    {
                        "name": name,
                        "size": len(archive),
                        "sha256": hashlib.sha256(archive).hexdigest(),
                        "extract": True,
                    }
                ],
                "download_bytes": len(archive),
            }
        ],
    }
    reg = tmp_path / f"rt-{sub}.json"
    reg.write_text(json.dumps(registry), encoding="utf-8")
    return ModelManager(reg, tmp_path / f"models-{sub}", url_for=lambda m, f: f"{base}/{f['name']}")


def _make_zip(entries: dict[str, bytes]) -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_archive_is_verified_extracted_and_removed(tmp_path, server):
    mgr = _zip_registry(tmp_path, server, _make_zip({"tool.exe": b"MZ" * 100, "lib/a.dll": b"x" * 50}), ["tool.exe"])
    m = mgr.model("rt")
    assert mgr.download("rt", accept_license=True, accept_bytes=m["download_bytes"])["state"] == "installed"
    d = mgr.path("rt")
    assert (d / "tool.exe").read_bytes() == b"MZ" * 100 and (d / "lib" / "a.dll").is_file()
    assert not (d / "pack.zip").exists()  # el ZIP ya verificado no se conserva
    assert mgr.installed_ids("runtime") == ["rt"] and mgr.verify("rt") == {"ok": True, "problems": []}
    (d / "tool.exe").unlink()
    assert mgr.status("rt")["state"] == "corrupt" and mgr.verify("rt")["problems"] == ["Falta tool.exe"]


def test_archive_with_unsafe_paths_or_missing_files_is_rejected(tmp_path, server):
    evil = _zip_registry(tmp_path, server, _make_zip({"../escapa.txt": b"no"}), [])
    with pytest.raises(VeditError) as exc:
        evil.download("rt", accept_license=True, accept_bytes=evil.model("rt")["download_bytes"])
    assert exc.value.code == "models.unsafe_archive" and not (tmp_path / "escapa.txt").exists()
    assert evil.status("rt")["state"] != "installed"
    incomplete = _zip_registry(tmp_path, server, _make_zip({"otra.txt": b"x"}), ["tool.exe"], "b")
    with pytest.raises(VeditError) as exc:
        incomplete.download("rt", accept_license=True, accept_bytes=incomplete.model("rt")["download_bytes"])
    assert exc.value.code == "models.integrity" and incomplete.status("rt")["state"] != "installed"


def _make_tar(entries: dict[str, bytes], extra=None) -> bytes:
    import io
    import tarfile

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as t:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        if extra:
            t.addfile(extra)
    return buf.getvalue()


def test_tar_archive_is_verified_extracted_and_removed(tmp_path, server):
    pack = _make_tar({"modelo/model.onnx": b"onnx" * 100, "modelo/LICENSE": b"MIT"})
    mgr = _zip_registry(tmp_path, server, pack, ["modelo/model.onnx"], "t", "pack.tar.bz2")
    assert (
        mgr.download("rt", accept_license=True, accept_bytes=mgr.model("rt")["download_bytes"])["state"] == "installed"
    )
    d = mgr.path("rt")
    assert (d / "modelo" / "model.onnx").read_bytes() == b"onnx" * 100 and not (d / "pack.tar.bz2").exists()
    assert mgr.verify("rt") == {"ok": True, "problems": []}


def test_tar_archive_with_unsafe_entries_is_rejected(tmp_path, server):
    import tarfile

    link = tarfile.TarInfo("enlace")
    link.type = tarfile.SYMTYPE
    link.linkname = "../../fuera"
    for sub, pack in (
        ("u", _make_tar({"../escapa.txt": b"no"})),
        ("v", _make_tar({"ok.txt": b"x"}, extra=link)),
    ):
        mgr = _zip_registry(tmp_path, server, pack, [], sub, "pack.tar.bz2")
        with pytest.raises(VeditError) as exc:
            mgr.download("rt", accept_license=True, accept_bytes=mgr.model("rt")["download_bytes"])
        assert exc.value.code == "models.unsafe_archive" and mgr.status("rt")["state"] != "installed"
    assert not (tmp_path / "escapa.txt").exists()


# ---- Etapa 9 del plan A–H, fase 1: versión anterior utilizable (`outdated`) y marcas antiguas ----------------------


def _catalog_with(tmp_path: Path, base: str, revision: str, renames: dict[str, str] | None = None) -> ModelManager:
    """El mismo modelo de prueba con otra revisión en el catálogo (y, si se pide, archivos con otro nombre y otro
    contenido), sobre la misma carpeta de modelos: lo que verá la app cuando cambie el catálogo con el modelo instalado."""
    renames = renames or {}
    files = [
        {"name": renames.get(n, n), "size": len(d) + 1, "sha256": hashlib.sha256(d + b"!").hexdigest()}
        for n, d in FILES.items()
    ]
    registry = {
        "schema_version": 1,
        "models": [
            {
                "id": "test-model",
                "kind": "asr",
                "name": "Modelo de prueba",
                "license": "MIT",
                "devices": ["cpu"],
                "source": {"type": "huggingface", "repo": "x/y", "revision": revision},
                "files": files,
                "download_bytes": sum(f["size"] for f in files),
            }
        ],
    }
    reg = tmp_path / f"models-{revision[:6]}.json"
    reg.write_text(json.dumps(registry), encoding="utf-8")
    return ModelManager(reg, tmp_path / "models", url_for=lambda m, f: f"{base}/{f['name']}")


def _tree(d: Path) -> dict[str, bytes]:
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


def test_a_new_catalog_revision_keeps_the_installed_version_usable(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    mgr.download("test-model", **auth(mgr))
    before = _tree(mgr.install_dir("test-model"))
    newer = _catalog_with(tmp_path, server, "b" * 40, renames={"model.bin": "modelo-nuevo.bin"})
    st = newer.status("test-model")
    assert st["state"] == "outdated"
    assert st["installed_revision"] == "a" * 40 and st["catalog_revision"] == "b" * 40
    assert st["structure_checked"] is True and st["reason"]
    # Sigue siendo utilizable: carpeta, lista de instalados y archivos de SU revisión (no los nombres del catálogo).
    assert newer.path("test-model") == mgr.install_dir("test-model")
    assert newer.installed_ids("asr") == ["test-model"]
    assert newer.installed_file("test-model", ".bin").name == "model.bin"
    assert newer.installed_file("test-model").name == "config.json"
    with pytest.raises(VeditError) as exc:
        newer.installed_file("test-model", ".gguf")
    assert exc.value.code == "models.file_missing"
    # «Verificar» compara con la marca de la versión instalada: está bien.
    assert newer.verify("test-model") == {"ok": True, "problems": []}
    # Descargar encima ya no destruye la versión que funciona: se rechaza sin red ni cambios en disco.
    n = len(Handler.requests)
    with pytest.raises(VeditError) as exc:
        newer.download("test-model", **auth(newer))
    assert exc.value.code == "models.update_unavailable"
    assert len(Handler.requests) == n
    after = _tree(mgr.install_dir("test-model"))
    after.pop("install.json"), before.pop("install.json")  # «Verificar» solo actualiza verified_at
    assert after == before
    assert not newer._partial_dir("test-model").exists()


def test_an_older_version_with_a_missing_or_changed_file_is_corrupt(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    mgr.download("test-model", **auth(mgr))
    d = mgr.install_dir("test-model")
    newer = _catalog_with(tmp_path, server, "b" * 40)
    (d / "tokenizer.json").write_bytes(b"recortado")
    st = newer.status("test-model")
    assert st["state"] == "corrupt" and "tokenizer.json" in st["reason"]
    with pytest.raises(VeditError) as exc:
        newer.path("test-model")
    assert exc.value.code == "models.not_installed"
    assert newer.installed_ids() == []
    assert not newer.verify("test-model")["ok"]


def test_verify_of_an_older_version_detects_tampering_with_its_own_hashes(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    mgr.download("test-model", **auth(mgr))
    p = mgr.install_dir("test-model") / "model.bin"
    data = bytearray(p.read_bytes())
    data[0] ^= 0xFF  # mismo tamaño, otro contenido
    p.write_bytes(bytes(data))
    newer = _catalog_with(tmp_path, server, "b" * 40)
    assert newer.status("test-model")["state"] == "outdated"  # el estado barato no recalcula hashes
    res = newer.verify("test-model")
    assert res["ok"] is False and res["problems"] == ["model.bin: el hash no coincide"]


def test_same_revision_behaves_exactly_as_before(tmp_path, server):
    """Con la revisión del catálogo nada cambia: falta un archivo → dañado, como hasta ahora."""
    mgr = make_manager(tmp_path, server)
    mgr.download("test-model", **auth(mgr))
    st = mgr.status("test-model")
    assert st["state"] == "installed" and st["installed_revision"] == "a" * 40
    (mgr.install_dir("test-model") / "config.json").unlink()
    st = mgr.status("test-model")
    assert st["state"] == "corrupt" and st["reason"].startswith("Faltan o están incompletos")


def test_the_new_install_marker_describes_its_own_revision(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    mgr.download("test-model", **auth(mgr))
    info = json.loads((mgr.install_dir("test-model") / "install.json").read_text(encoding="utf-8"))
    assert info["revision"] == "a" * 40 and info["verify_paths"] == [] and info["extracted"] == []
    assert "version" in info and [f["name"] for f in info["files"]] == list(FILES)


def test_the_new_marker_lists_what_was_extracted(tmp_path, server):
    Handler.served["pack.zip"] = _make_zip({"bin/llama-server.exe": b"exe", "bin/ggml.dll": b"dll"})
    mgr = _zip_registry(tmp_path, server, Handler.served["pack.zip"], ["bin/llama-server.exe"])
    mgr.download("rt", accept_license=True, accept_bytes=mgr.model("rt")["download_bytes"])
    info = json.loads((mgr.install_dir("rt") / "install.json").read_text(encoding="utf-8"))
    assert info["verify_paths"] == ["bin/llama-server.exe"]
    assert {e["path"] for e in info["extracted"]} == {"bin/llama-server.exe", "bin/ggml.dll"}
    assert all(e["size"] == 3 for e in info["extracted"])


def _old_marker_runtime(tmp_path: Path, entrypoints: dict[str, list[str]] | None, present: list[str]) -> ModelManager:
    """Un runtime descomprimido de una revisión anterior, con la marca de ANTES de la etapa 9 (sin `verify_paths` ni
    lista de lo descomprimido), y un catálogo que ya trae otra revisión con otros archivos esperados."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    registry = {
        "schema_version": 1,
        "models": [
            {
                "id": "rt",
                "kind": "runtime",
                "name": "Runtime de prueba",
                "license": "MIT",
                "devices": ["cpu"],
                "source": {"type": "url", "revision": "v2"},
                "verify_paths": ["llama-server.exe", "ggml-nuevo.dll"],
                "files": [{"name": "pack-v2.zip", "size": 10, "sha256": "0" * 64, "extract": True}],
                "download_bytes": 10,
            }
        ],
    }
    reg = tmp_path / "rt.json"
    reg.write_text(json.dumps(registry), encoding="utf-8")
    d = tmp_path / "models" / "runtime" / "rt"
    d.mkdir(parents=True)
    for rel in present:
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_bytes(b"x")
    marker = {
        "model_id": "rt",
        "revision": "v1",
        "installed_at": "2026-10-01T00:00:00+00:00",
        "verified_at": "2026-10-01T00:00:00+00:00",
        "files": [{"name": "pack-v1.zip", "size": 10, "sha256": "1" * 64, "extract": True}],
    }
    (d / "install.json").write_text(json.dumps(marker), encoding="utf-8")
    return ModelManager(reg, tmp_path / "models", entrypoints=entrypoints)


def test_an_old_marker_without_verify_paths_is_not_declared_corrupt(tmp_path):
    # Están los archivos que el código abre (aunque la revisión nueva espere otros): versión anterior utilizable,
    # avisando de que su estructura no se pudo comprobar del todo.
    mgr = _old_marker_runtime(tmp_path, {"runtime": ["llama-server.exe"]}, ["llama-server.exe", "ggml-viejo.dll"])
    st = mgr.status("rt")
    assert st["state"] == "outdated" and st["structure_checked"] is False
    assert mgr.installed_ids("runtime") == ["rt"]
    assert mgr.verify("rt") == {"ok": True, "problems": []}


def test_an_old_marker_without_the_files_the_code_opens_is_corrupt(tmp_path):
    mgr = _old_marker_runtime(tmp_path, {"runtime": ["llama-server.exe"]}, ["ggml-viejo.dll"])
    st = mgr.status("rt")
    assert st["state"] == "corrupt" and "llama-server.exe" in st["reason"]
    assert mgr.verify("rt")["problems"] == ["Falta llama-server.exe"]


def test_entrypoints_accept_wildcards(tmp_path):
    eps = {"runtime": ["nvidia/**/cublas64_12.dll"]}
    assert _old_marker_runtime(tmp_path / "a", eps, ["nvidia/cublas/bin/cublas64_12.dll"]).status("rt")["state"] == (
        "outdated"
    )
    assert _old_marker_runtime(tmp_path / "b", eps, ["nvidia/otra.dll"]).status("rt")["state"] == "corrupt"


def test_an_old_marker_that_does_not_describe_its_files_is_corrupt_not_a_crash(tmp_path):
    mgr = _old_marker_runtime(tmp_path, {}, ["llama-server.exe"])
    marker = tmp_path / "models" / "runtime" / "rt" / "install.json"
    info = json.loads(marker.read_text(encoding="utf-8"))
    del info["files"]
    marker.write_text(json.dumps(info), encoding="utf-8")
    st = mgr.status("rt")
    assert st["state"] == "corrupt" and "no describe sus archivos" in st["reason"]
    marker.write_text("[1, 2]", encoding="utf-8")  # JSON válido pero no es una marca
    assert mgr.status("rt")["state"] == "corrupt"


# ---- Correcciones tras la revisión de las fases 1 y 2: una sola fuente de entrypoints y errores precisos --------------


def test_every_manager_judges_old_markers_with_the_same_entrypoints(tmp_path):
    """Sin pasar nada, el gestor usa MODEL_ENTRYPOINTS: el backend y las capacidades juzgan igual."""
    assert MODEL_ENTRYPOINTS["runtime"] == ["llama-server.exe"]
    bad = _old_marker_runtime(tmp_path / "a", None, ["ggml-viejo.dll"])
    st = bad.status("rt")
    assert st["state"] == "corrupt" and st["problem"] == "files" and "llama-server.exe" in st["reason"]
    good = _old_marker_runtime(tmp_path / "b", None, ["llama-server.exe"])
    assert good.status("rt")["state"] == "outdated"


def test_capabilities_and_the_backend_agree_on_an_old_marker(tmp_path, monkeypatch):
    import vedit_ai.capabilities as caps

    def capability(mgr: ModelManager) -> dict:
        cfg = mgr.registry_path.parent / "config"
        cfg.mkdir(exist_ok=True)
        shutil.copy(mgr.registry_path, cfg / "models.json")
        monkeypatch.setattr(caps, "get_paths", lambda: SimpleNamespace(config=cfg, models=mgr.models_dir))
        return next(c for c in caps.ai_capabilities() if c.id == "model.rt")

    bad = _old_marker_runtime(tmp_path / "a", None, ["ggml-viejo.dll"])
    c = capability(bad)
    assert c.status == "missing_dependency" and "llama-server.exe" in c.reason
    good = _old_marker_runtime(tmp_path / "b", None, ["llama-server.exe"])
    c = capability(good)
    assert c.status == "available" and c.details["state"] == "outdated"


def test_unusable_error_tells_each_case_apart(tmp_path, server):
    mgr = make_manager(tmp_path, server)
    assert mgr.unusable_error("test-model").code == "models.not_installed"
    mgr.download("test-model", **auth(mgr))
    d = mgr.install_dir("test-model")
    assert mgr.unusable_error("test-model", "el archivo .gguf").code == "models.file_missing"
    (d / "tokenizer.json").unlink()
    err = mgr.unusable_error("test-model")
    assert err.code == "models.incomplete" and "tokenizer.json" in err.user_message
    (d / "install.json").write_text("[]", encoding="utf-8")
    assert mgr.status("test-model")["problem"] == "marker"
    assert mgr.unusable_error("test-model").code == "models.bad_marker"
    shutil.rmtree(d)
    (mgr._partial_dir("test-model")).mkdir(parents=True)
    (mgr._partial_dir("test-model") / "model.bin").write_bytes(b"a medias")
    err = mgr.unusable_error("test-model")
    assert err.code == "models.not_installed" and "a medias" in err.user_message
