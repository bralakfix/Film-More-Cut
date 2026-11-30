"""Gestor de modelos: catálogo fijado (config/models.json), descarga con autorización explícita,
reanudación, verificación SHA-256 y desinstalación.

Reglas de privacidad y coste:
- Nada se descarga sin que quien llama confirme la licencia y el tamaño exactos del catálogo.
- Las únicas conexiones de red de este módulo son las descargas de archivos del propio catálogo.
- Los archivos se escriben en `<modelos>/<tipo>/<id>.partial` y solo se mueven a su sitio definitivo cuando todos
  coinciden con el hash fijado: un modelo a medias o corrupto nunca se presenta como instalado.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tarfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from vedit_core.errors import VeditError
from vedit_core.schemas import validate

from ..asr.cuda import REQUIRED_DLLS
from ..diarization.sherpa import EMBEDDING, SEGMENTATION

Progress = Callable[[float], None]
CheckCancel = Callable[[], None]
Opener = Callable[..., object]
FreeBytes = Callable[[Path], int]

KIND_DIR = {
    "asr": "whisper",
    "llm": "llm",
    "runtime": "runtime",
    "vision": "vision",
    "denoise": "denoise",
    "diarization": "diarization",
    "gpu": "gpu",  # bibliotecas de NVIDIA para la GPU (ADR-0017)
}
CHUNK = 1 << 20
SPACE_MARGIN = 1 * 2**30
INSTALL_FILE = "install.json"
# Estados en los que el modelo se puede usar. `outdated` (etapa 9 del plan A–H): el catálogo trae otra revisión, pero la
# instalada está completa y sigue funcionando hasta que el usuario la actualice.
USABLE = ("installed", "outdated")

LLAMA_SERVER_EXE = "llama-server.exe"
# Única fuente (etapa 9): por tipo de modelo, los archivos que el código abre de verdad, con los mismos nombres que usan
# sus consumidores. Sirven para comprobar una versión anterior cuya marca no dice qué se descomprimió. Todo gestor los usa
# por defecto, así que el backend y las capacidades juzgan la integridad con el mismo criterio.
MODEL_ENTRYPOINTS: dict[str, list[str]] = {
    "runtime": [LLAMA_SERVER_EXE],
    "diarization": [SEGMENTATION, EMBEDDING],
    "gpu": [f"nvidia/**/{dll}" for dll in REQUIRED_DLLS],
}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def sha256_file(path: Path, progress: Callable[[int], None] | None = None) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(CHUNK):
            h.update(block)
            if progress:
                progress(len(block))
    return h.hexdigest()


def _default_free(path: Path) -> int:
    return shutil.disk_usage(path).free


def hf_url(model: dict, file: dict) -> str:
    if file.get("url"):
        return file["url"]
    src = model["source"]
    return f"https://huggingface.co/{src['repo']}/resolve/{src['revision']}/{file['name']}"


def extract_zip(archive: Path, dest: Path) -> list[str]:
    """Descomprime un ZIP en `dest` rechazando rutas que se salgan de la carpeta (zip-slip)."""
    root = dest.resolve()
    names = []
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            target = (dest / info.filename).resolve()
            if root != target and root not in target.parents:
                raise VeditError(
                    "models.unsafe_archive", f"El archivo comprimido contiene una ruta no permitida: {info.filename}"
                )
            names.append(info.filename)
        z.extractall(dest)
    return names


def extract_tar(archive: Path, dest: Path) -> list[str]:
    """Descomprime un TAR (.tar.bz2/.tar.gz) en `dest` rechazando rutas fuera de la carpeta, enlaces y archivos especiales."""
    root = dest.resolve()
    names = []
    with tarfile.open(archive) as t:
        members = t.getmembers()
        for info in members:
            target = (dest / info.name).resolve()
            if (root != target and root not in target.parents) or not (info.isfile() or info.isdir()):
                raise VeditError(
                    "models.unsafe_archive", f"El archivo comprimido contiene una ruta no permitida: {info.name}"
                )
            names.append(info.name)
        t.extractall(dest, members=members, filter="data")
    return names


def extract_archive(archive: Path, dest: Path) -> list[str]:
    """ZIP (también las ruedas .whl de PyPI, que son ZIP) o TAR."""
    return extract_zip(archive, dest) if archive.suffix in (".zip", ".whl") else extract_tar(archive, dest)


class ModelManager:
    def __init__(
        self,
        registry_path: Path,
        models_dir: Path,
        opener: Opener | None = None,
        url_for: Callable[[dict, dict], str] = hf_url,
        free: FreeBytes = _default_free,
        entrypoints: dict[str, list[str]] | None = None,
    ):
        self.registry_path = registry_path
        self.models_dir = models_dir
        self._opener = opener or urllib.request.urlopen
        self._url_for = url_for
        self._free = free
        # Por tipo de modelo, los archivos que el código abre de verdad (rutas relativas; admiten comodines, p. ej.
        # «nvidia/**/cublas64_12.dll»). Por defecto, MODEL_ENTRYPOINTS; las pruebas pueden pasar otros ({} = ninguno).
        self._entrypoints = MODEL_ENTRYPOINTS if entrypoints is None else entrypoints
        data = json.loads(registry_path.read_text(encoding="utf-8"))
        validate("models-registry", data)
        self._models = {m["id"]: m for m in data["models"]}

    # ---- Consulta ------------------------------------------------------------------------------
    def model(self, model_id: str) -> dict:
        if model_id not in self._models:
            raise VeditError("models.unknown", f"El modelo «{model_id}» no está en el catálogo.")
        return self._models[model_id]

    def install_dir(self, model_id: str) -> Path:
        m = self.model(model_id)
        return self.models_dir / KIND_DIR[m["kind"]] / m["id"]

    def _partial_dir(self, model_id: str) -> Path:
        d = self.install_dir(model_id)
        return d.with_name(d.name + ".partial")

    def _marker(self, model_id: str) -> dict | None:
        """La marca de instalación (`install.json`) leída, o None si no hay o está dañada."""
        marker = self.install_dir(model_id) / INSTALL_FILE
        if not marker.is_file():
            return None
        try:
            info = json.loads(marker.read_text(encoding="utf-8"))
        except ValueError:
            return None
        return info if isinstance(info, dict) else None

    @staticmethod
    def _exists(d: Path, rel: str) -> bool:
        if any(ch in rel for ch in "*?["):
            return any(p.is_file() for p in d.glob(rel))
        return (d / rel).is_file()

    def _older_status(self, m: dict, d: Path, info: dict) -> dict:
        """Estado de una instalación de otra revisión: se comprueba con SU marca (archivos y tamaños de esa revisión) y,
        si la marca no dice qué se descomprimió, con los archivos que el código abre de verdad. Nunca se declara dañada
        solo porque a la marca le falte `verify_paths` (marcas anteriores a la etapa 9)."""
        files = info.get("files")
        if not isinstance(files, list) or not files:
            return {
                "state": "corrupt",
                "problem": "marker",
                "reason": f"La marca de la versión instalada ({str(info.get('revision'))[:12]}) no describe sus archivos.",
                "installed_bytes": self._dir_size(d),
            }
        missing = [
            f["name"]
            for f in files
            if not f.get("extract") and (not (d / f["name"]).is_file() or (d / f["name"]).stat().st_size != f["size"])
        ]
        expected = info.get("verify_paths")
        structure_checked = True
        if expected is None:
            expected = self._entrypoints.get(m["kind"], [])
            structure_checked = not any(f.get("extract") for f in files)
        missing += [p for p in expected if not self._exists(d, p)]
        if missing:
            return {
                "state": "corrupt",
                "problem": "files",
                "reason": f"La versión instalada ({str(info.get('revision'))[:12]}) está incompleta: {', '.join(missing)}",
                "installed_bytes": self._dir_size(d),
            }
        return {
            "state": "outdated",
            "reason": "Hay una versión más reciente en el catálogo; la instalada está completa y sigue funcionando.",
            "installed_revision": info.get("revision"),
            "installed_version": info.get("version"),
            "catalog_revision": m["source"]["revision"],
            "structure_checked": structure_checked,
            "installed_at": info.get("installed_at"),
            "verified_at": info.get("verified_at"),
            "installed_bytes": self._dir_size(d),
        }

    def status(self, model_id: str) -> dict:
        """Estado barato (tamaños y marca de instalación, sin recalcular hashes)."""
        m = self.model(model_id)
        d = self.install_dir(model_id)
        marker = d / INSTALL_FILE
        if d.is_dir() and marker.is_file():
            try:
                info = json.loads(marker.read_text(encoding="utf-8"))
            except ValueError:
                info = None
            if not isinstance(info, dict):
                return {
                    "state": "corrupt",
                    "problem": "marker",
                    "reason": "La marca de instalación está dañada.",
                    "installed_bytes": 0,
                }
            if info.get("revision") != m["source"]["revision"]:
                return self._older_status(m, d, info)
            missing = [
                f["name"]
                for f in m["files"]
                if not f.get("extract")
                and (not (d / f["name"]).is_file() or (d / f["name"]).stat().st_size != f["size"])
            ] + [p for p in m.get("verify_paths", []) if not (d / p).is_file()]
            if missing:
                reason = f"Faltan o están incompletos: {', '.join(missing)}"
                return {"state": "corrupt", "problem": "files", "reason": reason, "installed_bytes": self._dir_size(d)}
            return {
                "state": "installed",
                "installed_revision": info.get("revision"),
                "installed_at": info.get("installed_at"),
                "verified_at": info.get("verified_at"),
                "installed_bytes": m["download_bytes"],
            }
        partial = self._partial_dir(model_id)
        if partial.is_dir() and any(partial.iterdir()):
            return {"state": "partial", "installed_bytes": self._dir_size(partial)}
        return {"state": "not_installed", "installed_bytes": 0}

    @staticmethod
    def _dir_size(d: Path) -> int:
        return sum(p.stat().st_size for p in d.rglob("*") if p.is_file())

    def list(self) -> list[dict]:
        return [{**m, "status": self.status(m["id"])} for m in self._models.values()]

    def path(self, model_id: str) -> Path:
        """Carpeta del modelo instalado. Vale también una versión anterior completa (`outdated`), que sigue en uso."""
        st = self.status(model_id)
        if st["state"] not in USABLE:
            raise VeditError(
                "models.not_installed",
                f"El modelo «{self.model(model_id)['name']}» no está instalado. Descárgalo desde el panel de modelos.",
            )
        return self.install_dir(model_id)

    def installed_file(self, model_id: str, suffix: str | None = None) -> Path:
        """Ruta de un archivo de la versión INSTALADA (según su marca, no según el catálogo): el primero cuyo nombre
        termina en `suffix`, o el primero si no se pide ninguno. Así una versión anterior con otros nombres de archivo
        sigue funcionando (etapa 9 del plan A–H)."""
        d = self.path(model_id)
        m = self.model(model_id)
        info = self._marker(model_id) or {}
        files = info.get("files") if isinstance(info.get("files"), list) else m["files"]
        names = [f["name"] for f in files if not f.get("extract")]
        if suffix:
            names = [n for n in names if n.lower().endswith(suffix.lower())]
        if not names:
            raise VeditError(
                "models.file_missing",
                f"La versión instalada de «{m['name']}» no tiene ningún archivo {suffix or ''}. Verifícala o reinstálala.",
            )
        return d / names[0]

    def ids(self, kind: str | None = None) -> list[str]:
        return [m["id"] for m in self._models.values() if kind is None or m["kind"] == kind]

    def installed_ids(self, kind: str | None = None) -> list[str]:
        """Modelos utilizables: instalados al día o en una versión anterior completa."""
        return [
            m["id"]
            for m in self._models.values()
            if (kind is None or m["kind"] == kind) and self.status(m["id"])["state"] in USABLE
        ]

    def unusable_error(self, model_id: str, entry: str | None = None) -> VeditError:
        """Por qué no se puede abrir el modelo, con un código distinto para cada caso (etapa 9 del plan A–H):
        - `models.not_installed`: no está instalado, o solo hay una descarga a medias;
        - `models.incomplete`: faltan archivos o no tienen el tamaño que dice su marca;
        - `models.bad_marker`: la marca de instalación está dañada o no describe sus archivos;
        - `models.file_missing`: está completo según su marca, pero no tiene el archivo que se abre (`entry`)."""
        name = self.model(model_id)["name"]
        st = self.status(model_id)
        if st["state"] in USABLE:
            what = entry or "el archivo que se abre"
            return VeditError(
                "models.file_missing",
                f"A la versión instalada de «{name}» le falta {what}. Verifícala desde el panel de modelos o reinstálala.",
            )
        if st["state"] == "corrupt" and st.get("problem") == "marker":
            return VeditError(
                "models.bad_marker",
                f"«{name}»: {st['reason']} Desinstálalo y vuelve a descargarlo desde el panel de modelos.",
            )
        if st["state"] == "corrupt":
            return VeditError(
                "models.incomplete",
                f"La instalación de «{name}» está incompleta ({st['reason']}). "
                "Verifícala o vuelve a descargarla desde el panel de modelos.",
            )
        if st["state"] == "partial":
            return VeditError(
                "models.not_installed",
                f"«{name}» no está instalado: su descarga quedó a medias. Reanúdala desde el panel de modelos.",
            )
        return VeditError(
            "models.not_installed", f"El modelo «{name}» no está instalado. Descárgalo desde el panel de modelos."
        )

    # ---- Descarga ------------------------------------------------------------------------------
    def download(
        self,
        model_id: str,
        *,
        accept_license: bool,
        accept_bytes: int,
        progress: Progress = lambda _f: None,
        check_cancel: CheckCancel = lambda: None,
    ) -> dict:
        """Descarga e instala un modelo. Exige confirmar licencia y tamaño exactos. Reanuda descargas parciales."""
        m = self.model(model_id)
        if not accept_license or accept_bytes != m["download_bytes"]:
            raise VeditError(
                "models.not_authorized",
                f"Para descargar «{m['name']}» hay que aceptar su licencia ({m['license']}) y confirmar su tamaño "
                f"({m['download_bytes'] / 2**20:.0f} MB).",
            )
        state = self.status(model_id)["state"]
        if state == "installed":
            return self.status(model_id)
        if state == "outdated":
            # Hoy, descargar encima borraría la versión que funciona antes de tener la nueva. La actualización
            # recuperable (preparar, verificar, reemplazar y poder volver atrás) llega con la fase 3 de la etapa 9.
            raise VeditError(
                "models.update_unavailable",
                f"«{m['name']}» tiene instalada una versión anterior que sigue funcionando. La actualización segura "
                "todavía no está disponible; no se ha tocado nada.",
            )

        self.models_dir.mkdir(parents=True, exist_ok=True)
        need = m["download_bytes"] + m.get("unpacked_bytes", 0) + SPACE_MARGIN
        free = self._free(self.models_dir)
        if free < need:
            raise VeditError(
                "models.no_space",
                f"No hay espacio para descargar «{m['name']}»: se necesitan {need / 2**30:.1f} GB y quedan {free / 2**30:.1f} GB.",
            )

        partial = self._partial_dir(model_id)
        partial.mkdir(parents=True, exist_ok=True)
        total = m["download_bytes"]
        done_before = 0
        for file in m["files"]:
            self._fetch_file(m, file, partial, done_before, total, progress, check_cancel)
            done_before += file["size"]

        # Verificación completa antes de publicar.
        for file in m["files"]:
            check_cancel()
            if sha256_file(partial / file["name"]) != file["sha256"]:
                (partial / file["name"]).unlink(missing_ok=True)
                raise VeditError(
                    "models.integrity",
                    f"El archivo «{file['name']}» no coincide con su hash esperado; se descartó. Vuelve a intentarlo.",
                )
        for file in m["files"]:
            if file.get("extract"):
                check_cancel()
                extract_archive(partial / file["name"], partial)
                (partial / file["name"]).unlink()
        missing = [p for p in m.get("verify_paths", []) if not (partial / p).is_file()]
        if missing:
            raise VeditError("models.integrity", f"Tras descomprimir faltan archivos esperados: {', '.join(missing)}.")
        # La marca describe la revisión instalada por sí sola (etapa 9): versión, archivos con su hash, rutas que deben
        # existir y lo que salió de descomprimir con su tamaño. Así se puede comprobar aunque el catálogo cambie.
        extracted = (
            [
                {"path": p.relative_to(partial).as_posix(), "size": p.stat().st_size}
                for p in sorted(partial.rglob("*"))
                if p.is_file() and p.name != INSTALL_FILE
            ]
            if any(f.get("extract") for f in m["files"])
            else []
        )
        (partial / INSTALL_FILE).write_text(
            json.dumps(
                {
                    "model_id": m["id"],
                    "revision": m["source"]["revision"],
                    "version": m.get("version"),
                    "installed_at": _now(),
                    "verified_at": _now(),
                    "files": m["files"],
                    "verify_paths": m.get("verify_paths", []),
                    "extracted": extracted,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        final = self.install_dir(model_id)
        if final.exists():
            shutil.rmtree(final)
        final.parent.mkdir(parents=True, exist_ok=True)
        partial.rename(final)
        progress(1.0)
        return self.status(model_id)

    def _fetch_file(
        self,
        m: dict,
        file: dict,
        partial: Path,
        done_before: int,
        total: int,
        progress: Progress,
        check_cancel: CheckCancel,
    ) -> None:
        target = partial / (file["name"] + ".part")
        final = partial / file["name"]
        if final.is_file() and final.stat().st_size == file["size"]:
            progress(min(0.99, (done_before + file["size"]) / total))
            return
        have = target.stat().st_size if target.is_file() else 0
        if have > file["size"]:
            target.unlink()
            have = 0
        if have < file["size"]:
            req = urllib.request.Request(self._url_for(m, file), headers={"User-Agent": "claude-edicion/0.4"})
            if have:
                req.add_header("Range", f"bytes={have}-")
            try:
                resp = self._opener(req, timeout=60)
            except (urllib.error.URLError, OSError) as exc:
                raise VeditError(
                    "models.network",
                    "No se pudo descargar el modelo: sin conexión o el servidor no responde. "
                    "Lo descargado se conserva y se reanudará.",
                    str(exc),
                ) from exc
            status = getattr(resp, "status", 200)
            mode = "ab" if have and status == 206 else "wb"
            if mode == "wb":
                have = 0  # el servidor no admite reanudar: se empieza de cero
            try:
                with resp, target.open(mode) as out:
                    while block := resp.read(CHUNK):
                        check_cancel()
                        out.write(block)
                        have += len(block)
                        progress(min(0.99, (done_before + have) / total))
            except (urllib.error.URLError, OSError, ConnectionError) as exc:
                raise VeditError(
                    "models.network",
                    "Se interrumpió la descarga del modelo. Lo descargado se conserva y se reanudará.",
                    str(exc),
                ) from exc
        if target.stat().st_size != file["size"]:
            raise VeditError(
                "models.incomplete",
                f"La descarga de «{file['name']}» quedó incompleta ({target.stat().st_size} de {file['size']} bytes).",
            )
        target.rename(final)

    # ---- Integridad y desinstalación ----------------------------------------------------------
    def verify(self, model_id: str, progress: Progress = lambda _f: None) -> dict:
        """Recalcula el SHA-256 de todos los archivos instalados. Con una versión anterior (otra revisión), compara con
        lo que dice SU marca, no con el catálogo actual (etapa 9)."""
        m = self.model(model_id)
        d = self.install_dir(model_id)
        info = self._marker(model_id)
        older = bool(info) and info.get("revision") != m["source"]["revision"] and isinstance(info.get("files"), list)
        files = info["files"] if older else m["files"]
        if older:
            expected = info.get("verify_paths")
            if expected is None:
                expected = self._entrypoints.get(m["kind"], [])
        else:
            expected = m.get("verify_paths", [])
        problems: list[str] = []
        total = sum(f["size"] for f in files) or 1
        done = [0]

        def advance(n: int) -> None:
            done[0] += n
            progress(min(0.99, done[0] / total))

        for path in expected:
            if not self._exists(d, path):
                problems.append(f"Falta {path}")
        for file in files:
            if file.get("extract"):
                advance(file["size"])  # el ZIP ya se verificó por hash al instalar y no se conserva
                continue
            p = d / file["name"]
            if not p.is_file():
                problems.append(f"Falta {file['name']}")
                continue
            if p.stat().st_size != file["size"]:
                problems.append(f"{file['name']}: tamaño {p.stat().st_size}, esperado {file['size']}")
            elif sha256_file(p, advance) != file["sha256"]:
                problems.append(f"{file['name']}: el hash no coincide")
        if not problems and (d / INSTALL_FILE).is_file():
            info = json.loads((d / INSTALL_FILE).read_text(encoding="utf-8"))
            info["verified_at"] = _now()
            (d / INSTALL_FILE).write_text(json.dumps(info, indent=2), encoding="utf-8")
        progress(1.0)
        return {"ok": not problems, "problems": problems}

    def uninstall(self, model_id: str) -> None:
        """Borra el modelo (y sus restos parciales). Solo toca carpetas dentro de la carpeta de modelos."""
        root = self.models_dir.resolve()
        for d in (self.install_dir(model_id), self._partial_dir(model_id)):
            if d.exists():
                if root not in d.resolve().parents:
                    raise VeditError("models.unsafe_path", "Ruta de modelo fuera de la carpeta de modelos.")
                shutil.rmtree(d)
