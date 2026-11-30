"""Reducción de ruido por modelo (Fase 9b): DeepFilterNet3 mediante el ejecutable `deep-filter` (MIT/Apache-2.0).

La herramienta lleva el modelo dentro y solo lee WAV de 48 kHz. El audio del medio se extrae a un WAV de 48 kHz (mono o
estéreo, como el original), se procesa con `-D` (compensa el retardo del modelo para que siga alineado con la imagen) y se
iguala la duración al original. El resultado se guarda aparte: el archivo original nunca se toca.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import wave
from collections.abc import Callable
from pathlib import Path

from vedit_core.errors import VeditError
from vedit_engine.media import ffmpeg

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
RATE = 48000
MIN_ATTEN_DB, MAX_ATTEN_DB = 6, 100  # límite de atenuación de la herramienta: 100 = sin límite (máxima limpieza)
DEFAULT_ATTEN_DB = 100

Hook = Callable[[subprocess.Popen], None]


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def extract_audio(media: Path, dst: Path, channels: int, on_process: Hook = lambda _p: None) -> None:
    """Audio del medio a WAV PCM de 16 bits y 48 kHz. `async=1:first_pts=0` hace que el instante 0 del WAV sea el instante 0
    del contenedor aunque el audio empiece más tarde (así `source_in` del clip vale igual en el original y en el limpio)."""
    cmd = [
        str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-i", str(media), "-vn", "-sn",
        "-af", f"aresample={RATE}:async=1:first_pts=0", "-ac", str(channels), "-c:a", "pcm_s16le", str(dst),
    ]  # fmt: skip
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=_NO_WINDOW)
    on_process(proc)
    err = proc.communicate()[1].decode("utf-8", "replace")
    if proc.returncode != 0:
        raise VeditError("denoise.extract_failed", "No se pudo extraer el audio del medio.", err[-300:])


def run_deep_filter(exe: Path, src: Path, out_dir: Path, atten_db: int, on_process: Hook = lambda _p: None) -> Path:
    cmd = [str(exe), "-D", "-a", str(atten_db), "-o", str(out_dir), str(src)]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=_NO_WINDOW)
    on_process(proc)
    err = proc.communicate()[1].decode("utf-8", "replace")
    out = out_dir / src.name
    if proc.returncode != 0 or not out.is_file():
        raise VeditError("denoise.failed", "DeepFilterNet no pudo procesar el audio.", err[-300:])
    return out


def denoise_media(
    exe: Path,
    media: Path,
    dst: Path,
    channels: int = 2,
    atten_db: int = DEFAULT_ATTEN_DB,
    on_process: Hook = lambda _p: None,
    check: Callable[[], None] = lambda: None,
    progress: Callable[[float], None] = lambda _f: None,
    tmp_dir: Path | None = None,
) -> dict:
    """Limpia el audio de `media` y lo escribe en `dst` (WAV de 48 kHz con la misma duración que el audio original)."""
    if not MIN_ATTEN_DB <= atten_db <= MAX_ATTEN_DB:
        raise VeditError(
            "denoise.bad_strength", f"El límite de atenuación debe estar entre {MIN_ATTEN_DB} y {MAX_ATTEN_DB} dB."
        )
    if not exe.is_file():
        raise VeditError(
            "models.not_installed", "Falta el modelo DeepFilterNet3. Descárgalo desde el panel de modelos."
        )
    channels = 1 if channels == 1 else 2
    with tempfile.TemporaryDirectory(prefix="dfn-", dir=tmp_dir) as tmp:
        tmp_path = Path(tmp)
        raw = tmp_path / "in.wav"
        progress(0.03)
        extract_audio(media, raw, channels, on_process)
        check()
        seconds = wav_seconds(raw)
        progress(0.1)
        (tmp_path / "out").mkdir()
        out = run_deep_filter(exe, raw, tmp_path / "out", atten_db, on_process)
        check()
        progress(0.9)
        # La herramienta puede dejar el WAV unas decenas de ms más corto: se rellena con silencio hasta la duración original.
        dst.parent.mkdir(parents=True, exist_ok=True)
        part = dst.with_suffix(".partial.wav")
        cmd = [
            str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-y", "-i", str(out),
            "-af", f"apad=whole_dur={seconds:.6f}", "-t", f"{seconds:.6f}", "-c:a", "pcm_s16le", str(part),
        ]  # fmt: skip
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=_NO_WINDOW)
        on_process(proc)
        err = proc.communicate()[1].decode("utf-8", "replace")
        if proc.returncode != 0:
            part.unlink(missing_ok=True)
            raise VeditError("denoise.extract_failed", "No se pudo escribir el audio limpio.", err[-300:])
        part.replace(dst)
    progress(1.0)
    return {"seconds": seconds, "channels": channels, "atten_db": atten_db}
