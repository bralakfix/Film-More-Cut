"""Lanzador del trabajador de transcripción: subproceso, progreso, cancelación y errores legibles."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from vedit_core.errors import VeditError

from . import profiles

Progress = Callable[[float, str | None], None]
OnProcess = Callable[[subprocess.Popen], None]
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def transcribe(
    *,
    model_dir: Path,
    ffmpeg: Path,
    media_path: Path,
    temp_dir: Path,
    profile: str | None = None,
    language: str | None = None,
    prompt: str | None = None,
    device: str = "auto",
    compute_type: str | None = None,
    time_range: tuple[float, float] | None = None,
    progress: Progress = lambda _f, _m=None: None,
    on_process: OnProcess = lambda _p: None,
    threads: int = 0,
) -> dict:
    """Transcribe un medio con faster-whisper en un subproceso. Devuelve el resultado del trabajador."""
    if not media_path.is_file():
        raise VeditError("asr.media_missing", f"No se encuentra el archivo: {media_path.name}", str(media_path))
    eff = profiles.resolve(profile, language, prompt)
    temp_dir.mkdir(parents=True, exist_ok=True)
    fd, spec_name = tempfile.mkstemp(suffix=".json", prefix="asr-spec-", dir=temp_dir)
    out_name = spec_name.replace("asr-spec-", "asr-out-")
    spec_path, out_path = Path(spec_name), Path(out_name)
    spec = {
        "model_dir": str(model_dir),
        "ffmpeg": str(ffmpeg),
        "media_path": str(media_path),
        "language": eff["language"],
        "prompt": eff["prompt"],
        "device": device,
        "compute_type": compute_type,
        "out": str(out_path),
        "range": list(time_range) if time_range else None,
        "threads": threads,
    }
    with open(fd, "w", encoding="utf-8") as f:
        json.dump(spec, f)

    cmd = [sys.executable, "-m", "vedit_ai.asr.worker", str(spec_path)]
    stderr_buf: list[str] = []
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_NO_WINDOW,
        )
        on_process(proc)
        assert proc.stdout is not None and proc.stderr is not None
        threading.Thread(target=lambda: stderr_buf.extend(proc.stderr), daemon=True).start()
        error_message: str | None = None
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            kind = ev.get("event")
            if kind == "loading":
                progress(0.02, f"Cargando el modelo en {'la GPU' if ev['device'] == 'cuda' else 'la CPU'}…")
            elif kind == "fallback":
                progress(0.03, ev["message"])
            elif kind == "loaded":
                progress(0.1, "Transcribiendo…")
            elif kind == "progress":
                progress(0.1 + 0.88 * min(1.0, ev["t"] / max(ev["total"], 0.001)), None)
            elif kind == "error":
                error_message = ev["message"]
        code = proc.wait()
        if code != 0 or not out_path.is_file():
            if error_message is None:
                error_message = "".join(stderr_buf).strip()[-300:] or f"el proceso terminó con código {code}"
            raise VeditError("asr.failed", "No se pudo transcribir el audio.", error_message)
        progress(1.0, None)
        return json.loads(out_path.read_text(encoding="utf-8"))
    finally:
        spec_path.unlink(missing_ok=True)
        out_path.unlink(missing_ok=True)
