"""Biblioteca de voces del usuario (reconocimiento de hablantes): nombre y huella de voz de cada persona.

Se guarda en `memory/voces/voces.json` de la carpeta de datos (la misma que conserva la memoria de estilo: no se borra al
actualizar ni al desinstalar) y vale para todos los proyectos. Solo está en este equipo. Guardar otra vez a alguien con
el mismo nombre afina su huella (media de las muestras) en vez de duplicarlo.
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

from vedit_ai.diarization.voices import normalize
from vedit_core.errors import VeditError

MAX_VOICES = 200


class VoiceLibrary:
    def __init__(self, folder: Path):
        self.path = folder / "voces.json"
        self._lock = threading.Lock()

    def _read(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [v for v in data.get("voices", []) if isinstance(v, dict) and v.get("embedding")] if isinstance(data, dict) else []

    def _write(self, voices: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "voices": voices}), encoding="utf-8")
        tmp.replace(self.path)

    def voices(self) -> list[dict]:
        """Con huellas (para reconocer)."""
        with self._lock:
            return self._read()

    def listing(self) -> list[dict]:
        """Sin huellas (para la interfaz)."""
        return [{k: v for k, v in voice.items() if k != "embedding"} for voice in self.voices()]

    def save(self, name: str, embedding: list[float], source: dict) -> dict:
        name = name.strip()
        if not name or len(name) > 40:
            raise VeditError("voices.bad_name", "El nombre debe tener entre 1 y 40 caracteres.")
        with self._lock:
            voices = self._read()
            same = next((v for v in voices if v["name"].lower() == name.lower()), None)
            now = datetime.now(UTC).isoformat()
            if same is not None:
                n = int(same.get("samples", 1))
                merged = normalize([(a * n + b) / (n + 1) for a, b in zip(same["embedding"], embedding, strict=True)])
                same.update(embedding=[round(float(x), 6) for x in merged], samples=n + 1, updated_at=now, source=source)
                voice = same
            else:
                if len(voices) >= MAX_VOICES:
                    raise VeditError("voices.full", f"Ya hay {MAX_VOICES} voces guardadas: borra alguna antes.")
                voice = {"id": uuid.uuid4().hex[:12], "name": name, "embedding": [round(float(x), 6) for x in embedding],
                         "samples": 1, "created_at": now, "updated_at": now, "source": source}  # fmt: skip
                voices.append(voice)
            self._write(voices)
            return {k: v for k, v in voice.items() if k != "embedding"}

    def delete(self, voice_id: str) -> None:
        with self._lock:
            voices = self._read()
            left = [v for v in voices if v["id"] != voice_id]
            if len(left) == len(voices):
                raise VeditError("voices.unknown", "Esa voz no está guardada.")
            self._write(left)
