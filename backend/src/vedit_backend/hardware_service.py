"""Perfil del equipo (ADR-0017, tarea C5).

El equipo se detecta una vez (vedit_engine.hardware, en segundo plano al arrancar el servicio) y se clasifica en básico,
medio o alto. El usuario puede fijar el perfil a mano en «Diagnóstico → Sistema y capacidades». El perfil cambia solo
valores por defecto:
- trabajos pesados a la vez (cupo `cpu_heavy` de la cola),
- altura de los proxys de edición,
- modelos de IA que se eligen cuando el usuario no ha elegido uno (los ligeros en un equipo básico).

Medio y alto conservan los valores de siempre. Mientras no hay detección (los primeros instantes del arranque) también.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import TYPE_CHECKING

from vedit_core.errors import VeditError
from vedit_engine import hardware

if TYPE_CHECKING:
    from .workspace import Workspace

log = logging.getLogger(__name__)

SETTING = "hardware.profile"
CHOICES = ("auto", "basico", "medio", "alto")
PROFILE_LABELS = {"basico": "Básico", "medio": "Medio", "alto": "Alto"}
# Lo que cambia cada perfil. A8 (simulación de 4 hilos sin GPU, RENDIMIENTO.md): un proxy de 360p ocupa un 45 % menos y
# pide 2,25 veces menos al visor que uno de 540p; Whisper small va a 1,49× tiempo real y usa 666 MB frente a 0,46× y
# 1871 MB de large-v3-turbo; y dos tareas pesadas a la vez se reparten 4 hilos y 8 GB.
TUNING = {
    "basico": {"heavy_jobs": 1, "proxy_height": 360, "light_ai": True},
    "medio": {"heavy_jobs": 2, "proxy_height": 540, "light_ai": False},
    "alto": {"heavy_jobs": 2, "proxy_height": 540, "light_ai": False},
}
DEFAULT_TUNING = TUNING["alto"]

# Límites que el usuario puede fijar encima del perfil (etapa 13 del plan A–H). Sin valor = automático.
SETTING_HEAVY = "hardware.heavy_jobs"
SETTING_GPU_AI = "hardware.gpu_for_ai"
SETTING_THREADS = "hardware.ai_threads"
SETTING_MIN_RAM = "hardware.min_free_ram_mb"
HEAVY_RANGE = (1, 4)
MIN_RAM_RANGE = (0, 8192)
# RAM libre mínima para arrancar un segundo trabajo pesado. Margen prudente, no medido: Whisper small ocupa unos 666 MB
# y large-v3-turbo unos 1871 MB (A8, RENDIMIENTO.md); con menos de 1,5 GB libres el segundo trabajo espera en cola.
DEFAULT_MIN_FREE_RAM_MB = 1536

# El equipo no cambia mientras el servicio está abierto: se detecta una vez por proceso.
_detected: dict | None = None
_detect_lock = threading.Lock()


class HardwareService:
    def __init__(self, ws: Workspace):
        self.ws = ws

    # ---- Detección ------------------------------------------------------------------------------------------------
    def detect(self) -> dict:
        """El equipo detectado (una vez; lo que no se pudo leer viene como «unknown»)."""
        global _detected
        with _detect_lock:
            if _detected is None:
                _detected = hardware.detect_hardware(self.ws.data_dir)
            return _detected

    def start(self) -> None:
        """Detecta en segundo plano y aplica el perfil: el arranque no espera a `nvidia-smi` ni al registro."""

        def run() -> None:
            try:
                self.detect()
                self.apply()
            except Exception:  # noqa: BLE001 - sin detección se quedan los valores de siempre
                log.exception("No se pudo detectar el equipo")

        threading.Thread(target=run, name="hardware-detect", daemon=True).start()

    # ---- Perfil ---------------------------------------------------------------------------------------------------
    def choice(self) -> str:
        value = self.ws.get_setting(SETTING)
        return value if value in CHOICES else "auto"

    def profile(self) -> str | None:
        """Perfil en uso: el elegido a mano o, en automático, el detectado (None mientras no hay detección)."""
        choice = self.choice()
        if choice != "auto":
            return choice
        return _detected["profile"] if _detected else None

    def tuning(self) -> dict:
        """Valores en uso: los del perfil, con los límites que el usuario haya fijado encima (etapa 13)."""
        profile = self.profile()
        base = dict(TUNING[profile] if profile else DEFAULT_TUNING)
        limits = self.limits()
        if limits["heavy_jobs"] is not None:
            base["heavy_jobs"] = limits["heavy_jobs"]
        return base

    # ---- Límites del usuario (etapa 13 del plan A–H) --------------------------------------------------------------
    def _int_setting(self, key: str, lo: int, hi: int) -> int | None:
        raw = self.ws.get_setting(key)
        try:
            value = int(raw) if raw is not None else None
        except ValueError:
            return None
        return value if value is not None and lo <= value <= hi else None

    @staticmethod
    def max_threads() -> int:
        return os.cpu_count() or 4

    def limits(self) -> dict:
        """Lo que el usuario fijó a mano. None = automático (el valor del perfil)."""
        return {
            "heavy_jobs": self._int_setting(SETTING_HEAVY, *HEAVY_RANGE),
            "gpu_for_ai": self.ws.get_setting(SETTING_GPU_AI) != "0",
            "ai_threads": self._int_setting(SETTING_THREADS, 1, self.max_threads()),
            "min_free_ram_mb": self._int_setting(SETTING_MIN_RAM, *MIN_RAM_RANGE),
        }

    def gpu_for_ai(self) -> bool:
        """Si la IA (Whisper en automático y el modelo de lenguaje) puede usar la GPU. Exportar con NVENC no depende de
        esto: es un bloque aparte de la GPU que casi no usa VRAM."""
        return self.limits()["gpu_for_ai"]

    def ai_threads(self) -> int:
        """Hilos de CPU para la IA (Whisper en CPU y el modelo de lenguaje). 0 = lo que decida cada motor."""
        return self.limits()["ai_threads"] or 0

    def min_free_ram_mb(self) -> int:
        chosen = self.limits()["min_free_ram_mb"]
        return DEFAULT_MIN_FREE_RAM_MB if chosen is None else chosen

    def set_limits(self, changes: dict) -> dict:
        """Cambia los límites. Cada clave admite un valor o None (volver a automático)."""
        if "heavy_jobs" in changes:
            self._store_int(SETTING_HEAVY, changes["heavy_jobs"], *HEAVY_RANGE, "Trabajos pesados a la vez")
        if "ai_threads" in changes:
            self._store_int(SETTING_THREADS, changes["ai_threads"], 1, self.max_threads(), "Hilos de CPU para la IA")
        if "min_free_ram_mb" in changes:
            self._store_int(SETTING_MIN_RAM, changes["min_free_ram_mb"], *MIN_RAM_RANGE, "RAM libre mínima")
        if "gpu_for_ai" in changes:
            value = changes["gpu_for_ai"]
            if value is not None and not isinstance(value, bool):
                raise VeditError("hardware.bad_limit", "«Usar la GPU para la IA» debe ser sí o no.")
            self.ws.set_setting(SETTING_GPU_AI, None if value in (None, True) else "0")
        self.apply()
        return self.status()

    def _store_int(self, key: str, value, lo: int, hi: int, label: str) -> None:
        if value is None:
            self.ws.set_setting(key, None)
            return
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise VeditError("hardware.bad_limit", f"{label}: elige un valor entre {lo} y {hi}.")
        self.ws.set_setting(key, str(value))

    def apply(self) -> None:
        self.ws.queue.set_capacity("cpu_heavy", self.tuning()["heavy_jobs"])
        self.ws.queue.set_min_free_ram(self.min_free_ram_mb())

    def set_choice(self, choice: str) -> dict:
        if choice not in CHOICES:
            raise VeditError("hardware.bad_profile", "Perfil desconocido: elige automático, básico, medio o alto.")
        self.ws.set_setting(SETTING, None if choice == "auto" else choice)
        self.apply()
        return self.status()

    def status(self) -> dict:
        info = self.detect()
        return {
            "detected": info,
            "choice": self.choice(),
            "profile": self.profile(),
            "tuning": self.tuning(),
            "limits": self.limits(),
            "limits_range": {
                "heavy_jobs": list(HEAVY_RANGE),
                "ai_threads": [1, self.max_threads()],
                "min_free_ram_mb": list(MIN_RAM_RANGE),
                "default_min_free_ram_mb": DEFAULT_MIN_FREE_RAM_MB,
            },
        }
