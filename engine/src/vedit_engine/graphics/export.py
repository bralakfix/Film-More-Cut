"""Exportación offscreen de escenas: fotogramas PNG con transparencia, dibujados por el MISMO código de TypeScript que usa
la vista previa, dentro de una ventana oculta de Electron (Chromium con rasterizado por software, sin GPU: determinista).

El resultado es una secuencia de PNG que FFmpeg superpone al montaje como cualquier otro clip con canal alfa. Una escena
que no cambia durante el clip se dibuja una sola vez.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_core.paths import get_paths

from . import scene as scene_mod

F = tb.FLICKS_PER_SECOND
RENDERER_VERSION = 1  # súbelo si cambia el dibujo: invalida la caché de fotogramas
FRAME_NAME = "frame_{:06d}.png"
FRAME_PATTERN = "frame_%06d.png"


@dataclass
class SceneJob:
    scene: dict
    width: int
    height: int
    times: list[int]  # instante de escena (flicks) de cada fotograma
    assets: dict[str, str] = field(default_factory=dict)  # «asset:…» / «media:id» → ruta absoluta
    key: str = ""
    verify: bool = False  # además, comprueba que un <canvas> normal da los mismos píxeles que el lienzo offscreen

    def __post_init__(self) -> None:
        if not self.key:
            blob = json.dumps(
                [RENDERER_VERSION, self.scene, self.width, self.height, self.times, self.assets], sort_keys=True
            )
            self.key = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]

    @property
    def static(self) -> bool:
        return len(self.times) == 1


def frame_times(scene: dict, source_in: int, duration: int, fps: Fraction) -> list[int]:
    """Instantes de escena de los fotogramas de un clip. Un solo fotograma si la escena no cambia en el clip."""
    count = max(1, round(Fraction(duration) * fps / F))
    if scene_mod.is_static(scene, source_in, source_in + duration):
        return [source_in]
    return [source_in + round(Fraction(k * F) / fps) for k in range(count)]


def resolve_assets(scene: dict, media_paths: dict[str, str]) -> dict[str, str]:
    """Rutas reales de las imágenes de la escena (`asset:` dentro de assets/, `media:` del proyecto)."""
    base = get_paths().assets.resolve()
    out: dict[str, str] = {}
    for src in scene_mod.image_sources(scene):
        kind, _, rest = src.partition(":")
        if kind == "asset":
            path = (base / rest).resolve()
            if base not in path.parents or not path.is_file():
                raise VeditError("scene.missing_asset", f"No se encuentra el recurso «{rest}».", src)
            out[src] = str(path)
        else:
            path_s = media_paths.get(rest)
            if not path_s or not Path(path_s).is_file():
                raise VeditError("scene.missing_asset", "Una imagen de la escena ya no está en el proyecto.", src)
            out[src] = path_s
    return out


def electron_command() -> list[str]:
    """Comando que lanza Electron para dibujar escenas. Instalado, es el propio ejecutable de la app (`VEDIT_ELECTRON_EXE`,
    que Electron pone al arrancar el servicio); en desarrollo, el Electron de `node_modules` con la carpeta de la app."""
    packaged = os.environ.get("VEDIT_ELECTRON_EXE")
    if packaged:
        if not Path(packaged).is_file():
            raise VeditError(
                "scene.renderer_missing",
                "Falta el ejecutable de la app que dibuja los gráficos. Reinstala el editor.",
                packaged,
            )
        return [packaged]
    root = get_paths().root
    exe = root / "node_modules" / "electron" / "dist" / ("electron.exe" if sys.platform == "win32" else "electron")
    main = root / "app" / "desktop" / "dist" / "main.js"
    bundle = root / "app" / "desktop" / "dist" / "scene-render.js"
    if not exe.is_file() or not main.is_file() or not bundle.is_file():
        raise VeditError(
            "scene.renderer_missing",
            "Falta el renderizador de gráficos (Electron compilado). Ejecuta «npm run build» y vuelve a exportar.",
            str(exe),
        )
    return [str(exe), str(root / "app" / "desktop")]


Runner = Callable[[list[str], float], subprocess.CompletedProcess]


def _run(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)


def render_frames(job: SceneJob, cache_dir: Path, runner: Runner = _run) -> Path:
    """Dibuja los fotogramas de `job` (o reutiliza los de la caché) y devuelve la carpeta con los PNG."""
    out = cache_dir / f"scene-{job.key}"
    done = out / "done.json"
    if done.is_file():
        try:
            meta = json.loads(done.read_text(encoding="utf-8"))
            if meta.get("frames") == len(job.times) and (out / FRAME_NAME.format(len(job.times) - 1)).is_file():
                return out
        except (OSError, json.JSONDecodeError):
            pass
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("frame_*.png"):
        stale.unlink()
    spec = out / "job.json"
    spec.write_text(
        json.dumps(
            {
                "scene": job.scene,
                "width": job.width,
                "height": job.height,
                "times": job.times,
                "assets": job.assets,
                "out": str(out),
                "fonts": str(get_paths().assets / "fonts"),
                "verify": job.verify,
            }
        ),
        encoding="utf-8",
    )
    cmd = [*electron_command(), "--vedit-scene-job", str(spec)]
    proc = runner(cmd, 120 + 0.25 * len(job.times))
    frames = sorted(out.glob("frame_*.png"))
    if proc.returncode != 0 or len(frames) != len(job.times):
        raise VeditError(
            "scene.render_failed",
            "No se pudieron dibujar los gráficos de la exportación.",
            ((proc.stderr or "") + (proc.stdout or "")).strip()[-400:] or f"{len(frames)}/{len(job.times)} fotogramas",
        )
    done.write_text(json.dumps({"frames": len(frames), "key": job.key}), encoding="utf-8")
    return out
