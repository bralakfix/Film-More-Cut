"""Tablas 3D de color (LUT): generación desde los parámetros del clip, formato .cube y aplicación de referencia.

Todo el color de un clip se «hornea» en una LUT 3D. La exportación la aplica con el filtro `lut3d` de FFmpeg
(interpolación trilineal) y la vista previa con una textura 3D en WebGL (también trilineal): misma tabla, mismo resultado.
Convención del arreglo: `lut[r, g, b, canal]`; en el archivo .cube el rojo varía más rápido.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from vedit_core.errors import VeditError

from . import model

DEFAULT_SIZE = 33
MAX_USER_SIZE = 129


def identity(size: int = DEFAULT_SIZE) -> np.ndarray:
    axis = np.linspace(0.0, 1.0, size)
    r, g, b = np.meshgrid(axis, axis, axis, indexing="ij")
    return np.stack([r, g, b], axis=-1)


def apply_lut(rgb: np.ndarray, lut: np.ndarray) -> np.ndarray:
    """Interpolación trilineal de `lut` en los píxeles `rgb` (…, 3) con valores 0–1."""
    n = lut.shape[0]
    p = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 1.0) * (n - 1)
    i0 = np.minimum(np.floor(p).astype(np.int64), n - 2)
    f = p - i0
    r0, g0, b0 = i0[..., 0], i0[..., 1], i0[..., 2]
    fr, fg, fb = f[..., 0:1], f[..., 1:2], f[..., 2:3]
    out = 0.0
    for dr in (0, 1):
        for dg in (0, 1):
            for db in (0, 1):
                w = (fr if dr else 1 - fr) * (fg if dg else 1 - fg) * (fb if db else 1 - fb)
                out = out + w * lut[r0 + dr, g0 + dg, b0 + db]
    return out


def bake(color: dict | None, size: int = DEFAULT_SIZE, user_lut: np.ndarray | None = None) -> np.ndarray:
    """LUT 3D de los ajustes de color (y de la LUT del usuario, si la hay)."""
    grid = identity(size)
    return model.grade(grid.reshape(-1, 3), color, user_lut).reshape(size, size, size, 3)


def to_cube(lut: np.ndarray, title: str = "vedit") -> str:
    n = lut.shape[0]
    lines = [f'TITLE "{title}"', f"LUT_3D_SIZE {n}", "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 1"]
    flat = np.transpose(lut, (2, 1, 0, 3)).reshape(-1, 3)  # azul más lento, rojo más rápido
    lines += [f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in flat]
    return "\n".join(lines) + "\n"


def parse_cube(text: str) -> np.ndarray:
    """LUT 3D de un archivo .cube. Admite DOMAIN_MIN/MAX 0–1; rechaza las LUT 1D con un error claro."""
    size = None
    rows: list[list[float]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        head = line.split()[0].upper()
        if head == "LUT_3D_SIZE":
            size = int(line.split()[1])
        elif head == "LUT_1D_SIZE":
            raise VeditError("color.lut_1d", "Esa LUT es 1D; solo se admiten LUT 3D (LUT_3D_SIZE).")
        elif head in ("TITLE", "DOMAIN_MIN", "DOMAIN_MAX", "LUT_3D_INPUT_RANGE", "LUT_1D_INPUT_RANGE"):
            if head in ("DOMAIN_MIN", "DOMAIN_MAX"):
                vals = [float(v) for v in line.split()[1:4]]
                if (head == "DOMAIN_MIN" and any(v != 0 for v in vals)) or (
                    head == "DOMAIN_MAX" and any(v != 1 for v in vals)
                ):
                    raise VeditError("color.lut_domain", "Solo se admiten LUT con dominio 0–1.")
        else:
            try:
                rows.append([float(v) for v in line.split()[:3]])
            except ValueError:
                continue
    if size is None or not 2 <= size <= MAX_USER_SIZE:
        raise VeditError("color.lut_invalid", "La LUT no declara un tamaño 3D válido (LUT_3D_SIZE).")
    if len(rows) != size**3:
        raise VeditError("color.lut_invalid", f"La LUT tiene {len(rows)} entradas y debería tener {size**3}.")
    arr = np.array(rows, dtype=np.float64).reshape(size, size, size, 3)  # [b, g, r, canal]
    return np.transpose(arr, (2, 1, 0, 3))


def load_cube(path: str | Path) -> np.ndarray:
    p = Path(path)
    if not p.is_file():
        raise VeditError("color.lut_missing", f"No se encuentra la LUT: {p.name}", str(p))
    return parse_cube(p.read_text(encoding="utf-8", errors="replace"))
