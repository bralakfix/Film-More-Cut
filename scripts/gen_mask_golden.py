"""Genera tests/fixtures/mask_cases.json: máscaras de ejemplo con su opacidad calculada por Python (la de la exportación).

La prueba de TypeScript (tests/ui/phase9.test.ts) calcula las mismas con `render/mask.ts` (la vista previa) y exige que
coincidan. Uso:  .\\.venv\\Scripts\\python.exe scripts\\gen_mask_golden.py
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from vedit_engine.effects import mask as M

ROOT = Path(__file__).resolve().parents[1]
W, H = 64, 48
CASES = [
    {"shape": "rect", "x": 0.4, "y": 0.6, "w": 0.5, "h": 0.3, "feather": 0.1},
    {"shape": "ellipse", "feather": 0.2, "invert": True},
    {"shape": "rounded", "w": 0.7, "h": 0.5, "radius": 0.5, "feather": 0.15},
    {"shape": "polygon", "sides": 6, "rotation": 20, "w": 0.8, "h": 0.8, "feather": 0.1},
    {"shape": "star", "sides": 5, "inner": 0.4, "w": 0.9, "h": 0.9, "feather": 0.0},
    {"shape": "star", "sides": 7, "inner": 0.6, "feather": 0.3, "invert": True},
    {"shape": "free", "points": [[0.1, 0.9], [0.9, 0.8], [0.6, 0.1], [0.3, 0.4]], "feather": 0.12},
    {
        "shape": "ellipse", "w": 0.8, "h": 0.8, "feather": 0.05,
        "also": [{"shape": "rounded", "w": 0.3, "h": 0.3, "radius": 0.4, "feather": 0.1, "op": "subtract"}],
    },
    {
        "shape": "rect", "x": 0.35, "w": 0.4, "h": 0.6, "feather": 0.0,
        "also": [{"shape": "polygon", "sides": 4, "x": 0.65, "w": 0.5, "h": 0.5, "op": "intersect"}, {"shape": "free", "points": [[0.6, 0.1], [0.9, 0.1], [0.75, 0.4]], "op": "add"}],
    },
]  # fmt: skip


def main() -> None:
    out = []
    for mask in CASES:
        a = M.alpha(mask, W, H)
        out.append({"mask": mask, "width": W, "height": H, "alpha": [round(float(v), 6) for v in a.flatten()]})
    path = ROOT / "tests" / "fixtures" / "mask_cases.json"
    path.write_text(json.dumps(out), encoding="utf-8")
    print(path, len(out), "casos", np.mean([len(c["alpha"]) for c in out]))


if __name__ == "__main__":
    main()
