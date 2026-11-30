"""Prepara las referencias de FFmpeg para medir la vista previa (shaders WebGL) frente a la exportación.

Genera en temp/parity/ las imágenes de entrada (A, B, mitad verde), la salida exacta de cada transición y de cada efecto
procesada por FFmpeg como en una exportación (YUV BT.709 de rango limitado), y las máscaras. Luego sirve la carpeta por HTTP
con CORS en el puerto 8899 para que una página del editor las compare con sus shaders (ver scripts/parity_check.js).

Uso:  .\\.venv\\Scripts\\python.exe scripts\\parity_prep.py [--no-serve]
"""

from __future__ import annotations

import http.server
import json
import socketserver
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "python"))

from vedit_engine.effects import mask as mask_mod  # noqa: E402
from vedit_engine.media import ffmpeg  # noqa: E402
from vedit_engine.plugins import PluginCatalog  # noqa: E402

OUT = ROOT / "temp" / "parity"
W, H = 640, 360
FF = str(ffmpeg.find_ffmpeg().ffmpeg)
TO_YUV = (
    "format=rgb24,scale=in_range=pc:out_range=tv:out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int,format=yuv420p,"
    "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"
)
TO_RGB = "scale=in_color_matrix=bt709:in_range=tv:out_range=pc:flags=accurate_rnd+full_chroma_int,format=rgb24"


def run(*args: str) -> None:
    subprocess.run([FF, "-v", "error", "-y", *args], check=True)


def make_inputs() -> None:
    run("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=1:d=1", "-frames:v", "1", str(OUT / "A.png"))
    run("-f", "lavfi", "-i", f"rgbtestsrc=s={W}x{H}:r=1:d=1", "-frames:v", "1", str(OUT / "B.png"))
    run(
        "-f", "lavfi", "-i", f"color=c=0x00ff00:s={W // 2}x{H}:d=1", "-f", "lavfi", "-i", f"testsrc2=s={W // 2}x{H}:d=1",
        "-filter_complex", "[0][1]hstack", "-frames:v", "1", str(OUT / "half.png"),
    )  # fmt: skip


def effect_reference(chain: str, source: str, name: str) -> None:
    run("-i", str(OUT / source), "-vf", f"{TO_YUV},{chain},{TO_RGB}", "-frames:v", "1", str(OUT / f"fx_{name}.png"))


def main(serve: bool) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    make_inputs()
    cat = PluginCatalog.load()
    manifest: dict = {"effects": [], "transitions": [], "masks": []}

    for rec in cat.records("effect"):
        name = rec.id.rsplit(".", 1)[1]
        params: dict = {}
        if name == "blur":
            params = {"amount": 6}
        elif name == "pixelate":
            params = {"block": 24}
        elif name == "saturation":
            params = {"amount": 1.5}
        elif name == "sharpen":
            params = {"amount": 0.8}
        chain, alpha = cat.effect_filter(rec.id, params)
        source = "half.png" if name == "chroma-key" else "A.png"
        if alpha:  # con transparencia: se compone sobre negro para poder compararlo como RGB
            run(
                "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:d=1", "-i", str(OUT / source), "-filter_complex",
                f"[1]{TO_YUV},{chain}[k];[0]format=yuv420p[b];[b][k]overlay=format=auto,{TO_RGB}", "-frames:v", "1",
                str(OUT / f"fx_{name}.png"),
            )  # fmt: skip
        else:
            effect_reference(chain, source, name)
        manifest["effects"].append(
            {"id": rec.id, "name": name, "params": params, "source": source, "preview": rec.entry["preview"]}
        )

    for rec in cat.records("transition"):
        name = rec.id.rsplit(".", 1)[1]
        xfade = cat.transition_filter(rec.id, {}, "1")
        for n in (5, 10, 15):  # a 20 fps y 1 s de duración, el fotograma n tiene progreso n/20
            run(
                "-loop", "1", "-framerate", "20", "-t", "1", "-i", str(OUT / "A.png"), "-loop", "1", "-framerate", "20", "-t", "1",
                "-i", str(OUT / "B.png"), "-filter_complex",
                f"[0]{TO_YUV}[a];[1]{TO_YUV}[b];[a][b]{xfade},{TO_RGB},select='eq(n,{n})'", "-vsync", "0",
                "-frames:v", "1", str(OUT / f"tr_{name}_{n}.png"),
            )  # fmt: skip
        manifest["transitions"].append(
            {
                "id": rec.id,
                "name": name,
                "progress": [0.25, 0.5, 0.75],
                "frames": [5, 10, 15],
                "preview": rec.entry["preview"],
            }
        )

    for i, m in enumerate(
        [
            {"shape": "ellipse", "x": 0.5, "y": 0.5, "w": 0.6, "h": 0.8, "feather": 0.1, "invert": False},
            {"shape": "rect", "x": 0.4, "y": 0.6, "w": 0.5, "h": 0.4, "feather": 0.0, "invert": True},
        ]
    ):
        (OUT / f"mask_{i}.pgm").write_bytes(mask_mod.pgm(m, W, H))
        run("-i", str(OUT / f"mask_{i}.pgm"), str(OUT / f"mask_{i}.png"))
        manifest["masks"].append({"index": i, "mask": m})

    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(
        f"Referencias en {OUT}: {len(manifest['effects'])} efectos, {len(manifest['transitions'])} transiciones, 2 máscaras"
    )
    if not serve:
        return

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(OUT), **k)

        def end_headers(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def log_message(self, *_):
            pass

    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", 8899), Handler) as srv:
        print("Sirviendo en http://127.0.0.1:8899/ (Ctrl+C para parar)")
        srv.serve_forever()


if __name__ == "__main__":
    main("--no-serve" not in sys.argv)
