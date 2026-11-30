"""Servidor local de modelos de lenguaje (llama.cpp `llama-server`): arranque, salud, parada y VRAM liberada.

Solo escucha en 127.0.0.1 y vive el tiempo que dura una tarea: al parar el proceso, la GPU queda libre para Whisper.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from vedit_core.errors import VeditError

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
HOST = "127.0.0.1"


def free_port() -> int:
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


class LlamaServer:
    def __init__(
        self,
        exe: Path,
        model: Path,
        *,
        ctx: int = 8192,
        gpu_layers: int = 99,
        threads: int | None = None,
        log_path: Path | None = None,
        on_process: Callable[[subprocess.Popen], None] = lambda _p: None,
    ):
        self.exe, self.model = Path(exe), Path(model)
        self.ctx, self.gpu_layers, self.threads = ctx, gpu_layers, threads
        self.log_path = log_path
        self._on_process = on_process
        self.port = 0
        self.proc: subprocess.Popen | None = None
        self._log = None
        self.started_in_s = 0.0

    @property
    def base_url(self) -> str:
        return f"http://{HOST}:{self.port}"

    def command(self) -> list[str]:
        cmd = [
            str(self.exe),
            "-m",
            str(self.model),
            "--host",
            HOST,
            "--port",
            str(self.port),
            "-c",
            str(self.ctx),
            "-ngl",
            str(self.gpu_layers),
            "-np",
            "1",
            "--jinja",
            "--no-webui",
        ]
        if self.threads:
            cmd += ["-t", str(self.threads)]
        return cmd

    def start(self, timeout: float = 240.0, check_cancel: Callable[[], None] = lambda: None) -> None:
        if not self.exe.is_file():
            raise VeditError(
                "llm.runtime_missing",
                "Falta el servidor de modelos de lenguaje (llama.cpp). Descárgalo desde el panel de modelos.",
                str(self.exe),
            )
        if not self.model.is_file():
            raise VeditError("llm.model_missing", "Falta el archivo del modelo de lenguaje.", str(self.model))
        self.port = free_port()
        out = subprocess.DEVNULL
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log = self.log_path.open("wb")
            out = self._log
        env = {**os.environ, "PATH": f"{self.exe.parent}{os.pathsep}{os.environ.get('PATH', '')}"}
        t0 = time.perf_counter()
        self.proc = subprocess.Popen(
            self.command(), stdout=out, stderr=subprocess.STDOUT, env=env, creationflags=_NO_WINDOW
        )
        self._on_process(self.proc)
        while True:
            check_cancel()
            code = self.proc.poll()
            if code is not None:
                self.stop()
                raise VeditError(
                    "llm.start_failed",
                    "El servidor del modelo de lenguaje se cerró al arrancar (¿poca memoria de vídeo?).",
                    self._tail_log() or f"código {code}",
                )
            try:
                with urllib.request.urlopen(f"{self.base_url}/health", timeout=2) as r:
                    if r.status == 200:
                        self.started_in_s = time.perf_counter() - t0
                        return
            except (urllib.error.URLError, OSError, ConnectionError):
                pass  # sigue cargando (503) o aún no escucha
            if time.perf_counter() - t0 > timeout:
                self.stop()
                raise VeditError(
                    "llm.start_timeout", "El modelo de lenguaje tardó demasiado en cargar.", self._tail_log()
                )
            time.sleep(0.4)

    def _tail_log(self) -> str:
        if self.log_path is None or not self.log_path.is_file():
            return ""
        return self.log_path.read_text(encoding="utf-8", errors="replace")[-400:]

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if self._log is not None:
            self._log.close()
            self._log = None

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def health(self) -> dict:
        with urllib.request.urlopen(f"{self.base_url}/health", timeout=5) as r:
            return json.loads(r.read())

    def __enter__(self) -> LlamaServer:
        self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.stop()
