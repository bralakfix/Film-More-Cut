"""Caché direccionada por contenido (ADR-12) con cuota y expulsión LRU.

La clave depende de la huella del origen, del tipo de derivado, de sus parámetros y de la
versión de la herramienta: si nada de eso cambia, el trabajo costoso no se repite.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

DEFAULT_QUOTA_BYTES = 80 * 2**30


def derived_key(kind: str, fingerprint: str, params: dict, tool_version: str) -> str:
    blob = json.dumps({"k": kind, "f": fingerprint, "p": params, "t": tool_version}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


class ContentCache:
    def __init__(self, root: Path, quota_bytes: int = DEFAULT_QUOTA_BYTES):
        self.root = root
        self.quota_bytes = quota_bytes

    def path(self, kind: str, key: str, ext: str) -> Path:
        return self.root / kind / key[:2] / f"{key}{ext}"

    def get(self, kind: str, key: str, ext: str) -> Path | None:
        p = self.path(kind, key, ext)
        if p.is_file():
            os.utime(p)  # marca de uso para la expulsión LRU
            return p
        return None

    def commit(self, tmp: Path, kind: str, key: str, ext: str) -> Path:
        """Mueve un resultado terminado a la caché de forma atómica."""
        dest = self.path(kind, key, ext)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, dest)
        return dest

    def usage(self) -> int:
        return sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file())

    def stats(self) -> dict:
        """Resumen de uso de la caché: bytes totales, número de archivos y desglose por categoría (`kind`)."""
        by_kind: dict[str, dict[str, int]] = {}
        total_bytes = 0
        total_files = 0
        if self.root.is_dir():
            for kind_dir in sorted(p for p in self.root.iterdir() if p.is_dir()):
                k_bytes = 0
                k_files = 0
                for f in kind_dir.rglob("*"):
                    if f.is_file():
                        sz = f.stat().st_size
                        k_bytes += sz
                        k_files += 1
                by_kind[kind_dir.name] = {"bytes": k_bytes, "files": k_files}
                total_bytes += k_bytes
                total_files += k_files
        return {
            "total_bytes": total_bytes,
            "quota_bytes": self.quota_bytes,
            "files": total_files,
            "by_kind": by_kind,
        }

    def evict(
        self,
        max_bytes: int | None = None,
        protect: set[Path] | None = None,
        kind: str | None = None,
    ) -> list[Path]:
        """Borra los derivados menos usados hasta quedar bajo la cuota. Solo toca archivos de la caché."""
        limit = self.quota_bytes if max_bytes is None else max(0, max_bytes)
        base = (self.root / kind) if kind else self.root
        if not base.is_dir():
            return []
        protected = {p.resolve() for p in (protect or set())}
        all_files = [p for p in base.rglob("*") if p.is_file()]
        total = sum(p.stat().st_size for p in all_files)
        files = [p for p in all_files if p.resolve() not in protected]
        removed: list[Path] = []
        for p in sorted(files, key=lambda f: f.stat().st_mtime):
            if total <= limit:
                break
            sz = p.stat().st_size
            try:
                p.unlink()
            except OSError:
                continue
            total -= sz
            removed.append(p)
        return removed


def touch_age(path: Path, seconds_ago: float) -> None:
    """Auxiliar para pruebas: envejece la marca de uso de un archivo."""
    t = time.time() - seconds_ago
    os.utime(path, (t, t))
