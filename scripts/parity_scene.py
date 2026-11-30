"""Exporta con Electron los fotogramas de una escena de prueba a temp/parity/ (junto a su JSON) para compararlos con lo que
dibuja la vista previa del editor en el navegador (ver scripts/parity_scene.js). Uso: .\\.venv\\Scripts\\python.exe scripts\\parity_scene.py"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from vedit_engine.graphics import SceneJob, render_frames

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "temp" / "parity"
F = 705_600_000
W, H = 640, 360
TIMES = [0, F // 2, F, 3 * F // 2, 2 * F]

SCENE = {
    "schema_version": 1,
    "nodes": [
        {
            "id": "bg",
            "type": "shape",
            "shape": "rect",
            "x": 0.5,
            "y": 0.5,
            "width_frac": 0.8,
            "height": 0.4,
            "radius": 0.04,
            "fill": "#1a73e8",
            "stroke": {"color": "#ffffff", "width": 0.01},
        },
        {
            "id": "t",
            "type": "text",
            "text": "Hola {value} %",
            "font": "Montserrat",
            "style": "Bold",
            "size": 0.09,
            "color": "#ffffff",
            "shadow": {"color": "#000000", "blur": 0.01, "dx": 0.004, "dy": 0.004},
            "decimals": 1,
            "rotation": 3,
            "keys": {
                "value": [{"t": 0, "v": 0}, {"t": 2 * F, "v": 100}],
                "opacity": [{"t": 0, "v": 0.2}, {"t": F, "v": 1}],
            },
        },
        {
            "id": "a",
            "type": "shape",
            "shape": "arrow",
            "x": 0.2,
            "y": 0.8,
            "dx": 0.3,
            "dy": -0.2,
            "head": 0.05,
            "stroke": {"color": "#ffd60a", "width": 0.012},
            "keys": {"draw": [{"t": 0, "v": 0}, {"t": 2 * F, "v": 1}]},
        },
        {
            "id": "c",
            "type": "shape",
            "shape": "ellipse",
            "x": 0.8,
            "y": 0.25,
            "width": 0.2,
            "height": 0.2,
            "stroke": {"color": "#ff3b30", "width": 0.01},
        },
        {
            "id": "g",
            "type": "group",
            "x": 0.15,
            "y": 0.2,
            "scale": 1.2,
            "children": [
                {
                    "id": "gt",
                    "type": "text",
                    "text": "Grupo\nen dos líneas",
                    "font": "Anton",
                    "size": 0.06,
                    "color": "#ffe600",
                    "align": "left",
                    "ax": 0,
                    "x": 0,
                    "y": 0,
                }
            ],
        },
    ],
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    out = render_frames(SceneJob(SCENE, W, H, TIMES), ROOT / "temp" / "parity_scene")
    for i in range(len(TIMES)):
        shutil.copy(out / f"frame_{i:06d}.png", OUT / f"scene_{i}.png")
    (OUT / "scene.json").write_text(
        json.dumps({"scene": SCENE, "times": TIMES, "width": W, "height": H}), encoding="utf-8"
    )
    print(f"{len(TIMES)} fotogramas de escena en {OUT}")


if __name__ == "__main__":
    main()
