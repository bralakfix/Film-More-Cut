"""Descarga e instala modelos/herramientas del catálogo (config/models.json) desde la línea de comandos.

Uso:  .\\.venv\\Scripts\\python.exe scripts\\download_models.py <id> [<id> ...]

Muestra tamaño y licencia y exige `--yes` para confirmar (igual que la API: sin confirmar el tamaño exacto no se descarga).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from vedit_ai.models import ModelManager  # noqa: E402


def main() -> None:
    ids = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not ids:
        sys.exit("Indica al menos un id del catálogo.")
    mgr = ModelManager(ROOT / "config" / "models.json", ROOT / "models")
    for model_id in ids:
        m = mgr.model(model_id)
        print(
            f"{m['name']}: {m['download_bytes']:,} bytes ({m['download_bytes'] / 2**20:.2f} MB) · licencia {m['license']}"
        )
        if "--yes" not in sys.argv:
            sys.exit("Falta --yes para confirmar licencia y tamaño.")
        install(mgr, model_id, m["download_bytes"])


def install(mgr: ModelManager, model_id: str, size: int) -> None:
    t0, last = time.time(), [0.0]

    def progress(f: float) -> None:
        if f - last[0] >= 0.05:
            last[0] = f
            print(f"  {f * 100:5.1f} %  ({time.time() - t0:.0f} s)", flush=True)

    mgr.download(model_id, accept_license=True, accept_bytes=size, progress=progress)
    print(f"  instalado: {mgr.status(model_id)['state']} en {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
