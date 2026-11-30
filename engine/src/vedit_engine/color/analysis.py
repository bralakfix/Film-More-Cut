"""Análisis de color: balance de blancos (cuentagotas y automático), perfil del material (HDR / Log) y presets."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np

from vedit_core.errors import SchemaValidationError, VeditError
from vedit_core.schemas import validate

from ..media import ffmpeg
from . import model

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
NEUTRAL_FLOOR, NEUTRAL_CEIL = 0.06, 0.94  # el balance automático ignora lo casi negro y lo quemado
MAX_CHROMA = 0.55  # y lo muy saturado (suelen ser objetos de color, no la iluminación)


def wb_from_patch(rgb: np.ndarray, base_color: dict | None = None) -> dict:
    """Temperatura y matiz (−100…100) que vuelven neutro un parche `rgb` (0–255 o 0–1) tras el color actual del clip.

    Se resuelve en luz lineal: la temperatura reparte ganancia entre rojo y azul y el matiz mueve el verde, igual que
    `model.white_balance_gains`. Devuelve también `clamped` si hizo falta recortar a ±100."""
    arr = np.asarray(rgb, dtype=float)
    if arr.max() > 1.0:
        arr = arr / 255.0
    base = {k: v for k, v in (base_color or {}).items() if k not in ("temperature", "tint")}
    arr = model.grade(arr, base) if not model.is_identity(base) else arr
    lin = np.clip(arr, 1e-4, 1.0) ** model.GAMMA
    a = float(
        np.log2(lin[1] / lin[0])
    )  # pasos de luz (base 2, como las ganancias) que faltan de rojo respecto al verde
    b = float(np.log2(lin[1] / lin[2]))
    n = (a + b) / (2 * model.TINT_CROSS + 2 * model.TINT_STOPS)  # en las unidades de t/100
    t = (a - b) / (2 * model.TEMP_STOPS)
    out = {"temperature": 100 * t, "tint": 100 * n}
    clamped = any(abs(v) > 100 for v in out.values())
    return {k: round(float(np.clip(v, -100, 100)), 1) for k, v in out.items()} | {"clamped": clamped}


def gray_world_patch(frame: np.ndarray) -> np.ndarray:
    """Color medio de los píxeles «neutros posibles» de un fotograma RGB 0–255 (sin negros, quemados ni muy saturados)."""
    px = frame.reshape(-1, 3).astype(float) / 255.0
    luma = px @ model.LUMA
    chroma = px.max(axis=1) - px.min(axis=1)
    keep = (luma > NEUTRAL_FLOOR) & (luma < NEUTRAL_CEIL) & (chroma < MAX_CHROMA)
    if keep.sum() < max(16, 0.01 * len(px)):
        keep = (luma > 0.02) & (luma < 0.98)
    return px[keep].mean(axis=0) * 255.0


AUTO_MID = 0.45  # mediana de luminancia objetivo (codificada) tras el color automático
AUTO_SPREAD = 0.88  # distancia objetivo entre el percentil 1 y el 99 de la luminancia
AUTO_EV = 1.0  # corrección de exposición máxima (pasos): una escena oscura o clara a propósito no se «arregla» del todo
AUTO_CONTRAST = (-20.0, 30.0)
AUTO_DEFAULT_STRENGTH = 0.8
AUTO_WB_LIMIT = 60.0  # el balance automático no pasa de ±60 (más suele ser un objeto de color, no la luz)
AUTO_NEUTRAL_CHROMA = 0.22  # píxel «casi gris»: diferencia entre canales menor que esto
AUTO_NEUTRAL_MIN = 0.02  # hacen falta al menos un 2 % de píxeles casi grises para corregir el blanco


def auto_color(frames: list[np.ndarray], strength: float = AUTO_DEFAULT_STRENGTH) -> dict:
    """Color automático estadístico (sin modelo) a partir de fotogramas RGB 0–255 del clip: balance de blancos con los
    píxeles casi grises (si no hay bastantes, no se toca el blanco), exposición que lleva la mediana de la luminancia a un
    gris medio sin quemar las luces, y contraste que reparte los niveles. Devuelve los parámetros de color (temperatura,
    matiz, exposición, contraste) multiplicados por `strength` (0–1) y `neutral` (fracción de píxeles casi grises)."""
    px = np.concatenate([f.reshape(-1, 3) for f in frames]).astype(np.float64) / 255.0
    luma0 = px @ model.LUMA
    chroma = px.max(axis=1) - px.min(axis=1)
    neutral = (luma0 > NEUTRAL_FLOOR) & (luma0 < NEUTRAL_CEIL) & (chroma < AUTO_NEUTRAL_CHROMA)
    share = float(neutral.mean()) if len(px) else 0.0
    wb = {"temperature": 0.0, "tint": 0.0}
    if share >= AUTO_NEUTRAL_MIN:
        found = wb_from_patch(px[neutral].mean(axis=0))
        wb = {k: float(np.clip(found[k], -AUTO_WB_LIMIT, AUTO_WB_LIMIT)) for k in wb}
    x = model.grade(px, wb)
    luma = x @ model.LUMA
    p50, p99 = np.percentile(luma, [50, 99])
    ev = float(np.log2(max(AUTO_MID, 1e-4) ** model.GAMMA / max(p50, 1e-4) ** model.GAMMA))
    ev_max = float(-np.log2(max(p99, 1e-4) ** model.GAMMA))  # no subir más de lo que deja el percentil 99
    ev = float(np.clip(ev, -AUTO_EV, min(AUTO_EV, max(0.0, ev_max))))
    x = model.grade(x, {"exposure": ev})
    p1, p99 = np.percentile(x @ model.LUMA, [1, 99])
    contrast = float(np.clip((AUTO_SPREAD / max(p99 - p1, 1e-3) - 1) * 100, *AUTO_CONTRAST))
    s = float(np.clip(strength, 0.0, 1.0))
    return {
        "temperature": round(wb["temperature"] * s, 1),
        "tint": round(wb["tint"] * s, 1),
        "exposure": round(ev * s, 2),
        "contrast": round(contrast * s, 1),
        "neutral": round(share, 3),
    }


MATCH_STD_FLOOR = 0.01  # igualar: margen de la dispersión (0–1, unos 2,5 niveles de 255)


def match_color(src_frames: list[np.ndarray], ref_frames: list[np.ndarray], src_color: dict | None, ref_color: dict | None,
                strength: float = 1.0) -> tuple[dict, float]:  # fmt: skip
    """Igualar color (Fase 12, estadístico, sin modelo): las ruedas de sombras y luces que llevan la media y la dispersión
    de cada canal del clip a las del de referencia. Se miden el clip con su color sin ruedas, HSL ni curva (lo que hay
    antes de las ruedas) y la referencia con todo su color. Devuelve las ruedas (`lift`, `gain`; la gamma vuelve a 0
    porque no es lineal y estropearía la igualación) y cuánto pedía la corrección respecto a lo que alcanzan las ruedas
    (1 = justo el tope; por encima, se quedó corta).

    Las ruedas son lineales por canal: out = G·(x + L·(1 − x)) = G·L + G·(1 − L)·x. Para out = k·x + b (k = σref / σclip,
    b = μref − k·μclip): G = k + b y L = b / G, recortados a lo que alcanzan las ruedas."""
    base = {k: v for k, v in (src_color or {}).items() if k not in ("wheels", "hsl", "curve")}
    src = model.grade(np.concatenate([f.reshape(-1, 3) for f in src_frames]).astype(np.float64) / 255.0, base)
    ref = model.grade(np.concatenate([f.reshape(-1, 3) for f in ref_frames]).astype(np.float64) / 255.0, ref_color)
    mu_s, mu_r = src.mean(axis=0), ref.mean(axis=0)
    # El margen evita dividir por casi cero en imágenes planas (dos negros iguales deben dar k = 1, no 0).
    k = (ref.std(axis=0) + MATCH_STD_FLOOR) / (src.std(axis=0) + MATCH_STD_FLOOR)
    b = mu_r - k * mu_s
    gain = (k + b - 1) / model.GAIN_SCALE  # en unidades de la rueda (−1…1), sin recortar
    lift = b / np.clip(k + b, 1 - model.GAIN_SCALE, 1 + model.GAIN_SCALE) / model.LIFT_SCALE
    reach = float(max(np.abs(gain).max(), np.abs(lift).max()))
    s = float(np.clip(strength, 0.0, 1.0))
    wheels = {"lift": [round(float(v), 3) for v in np.clip(lift * s, -1, 1)],
              "gain": [round(float(v), 3) for v in np.clip(gain * s, -1, 1)]}  # fmt: skip
    return wheels, round(reach, 3)


def extract_frame(path: Path, t_s: float, width: int = 320) -> np.ndarray:
    """Fotograma del medio en `t_s` como RGB 8 bits (bt709 → RGB completo), reducido a `width` px de ancho."""
    cmd = [
        str(ffmpeg.find_ffmpeg().ffmpeg), "-v", "error", "-ss", f"{max(0.0, t_s):.6f}", "-i", str(path), "-frames:v", "1",
        "-vf", f"scale={width}:-2:in_range=tv:out_range=pc,format=rgb24", "-f", "rawvideo", "-",
    ]  # fmt: skip
    proc = subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)
    if proc.returncode != 0 or not proc.stdout:
        raise VeditError(
            "color.frame_failed", "No se pudo leer el fotograma.", proc.stderr.decode("utf-8", "replace")[-200:]
        )
    probe = subprocess.run(
        [str(ffmpeg.find_ffmpeg().ffprobe), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, creationflags=_NO_WINDOW,
    )  # fmt: skip
    w0, h0 = (int(x) for x in probe.stdout.strip().split(",")[:2])
    h = round(h0 * width / w0 / 2) * 2
    return np.frombuffer(proc.stdout, np.uint8).reshape(h, width, 3)


def sample_point(frame: np.ndarray, x: float, y: float, radius: float = 0.02) -> np.ndarray:
    """Color medio de un círculo (fracciones del cuadro) alrededor de un punto: el cuentagotas."""
    h, w = frame.shape[:2]
    cx, cy, r = x * (w - 1), y * (h - 1), max(1.5, radius * w)
    yy, xx = np.mgrid[0:h, 0:w]
    mask = (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
    return frame[mask].astype(float).mean(axis=0)


# ---- Perfil del material (HDR / Log) ---------------------------------------------------------------------------

LOG_HINTS = (
    "slog",
    "s-log",
    "vlog",
    "v-log",
    "clog",
    "c-log",
    "nlog",
    "n-log",
    "flog",
    "f-log",
    "dlog",
    "d-log",
    "log3g10",
    "redlog",
    "arri logc",
    "logc",
)


def detect_profile(probe: dict) -> dict:
    """Perfil de color probable del medio a partir de sus metadatos. El Log NO se puede saber con certeza: se avisa y
    hay que confirmarlo; las etiquetas HLG/PQ sí son explícitas."""
    video = (probe or {}).get("video") or {}
    trc = (video.get("color_transfer") or "").lower()
    prim = (video.get("color_primaries") or "").lower()
    camera = (probe or {}).get("camera") or {}
    text = " ".join(str(v) for v in (camera.get("make"), camera.get("model"))).lower()
    tag_blob = (probe or {}).get("tags_blob", "").lower()
    if trc == "arib-std-b67":
        return {"kind": "hlg", "label": "HDR (HLG)", "tone_mapped": True,
                "message": "Este video es HDR (HLG). Se convierte a SDR (BT.709) con tone mapping al exportar y en la vista previa de color."}  # fmt: skip
    if trc == "smpte2084":
        return {"kind": "pq", "label": "HDR (PQ/HDR10)", "tone_mapped": True,
                "message": "Este video es HDR (PQ). Se convierte a SDR (BT.709) con tone mapping al exportar."}  # fmt: skip
    if prim.startswith("bt2020"):
        return {"kind": "wide_gamut", "label": "Gama amplia (BT.2020)", "tone_mapped": False,
                "message": "Este video usa primarios BT.2020 sin HDR declarado; se exporta como BT.709 y algunos colores pueden perder saturación."}  # fmt: skip
    if any(h in text or h in tag_blob for h in LOG_HINTS):
        return {"kind": "log_suspected", "label": "Posible perfil Log", "tone_mapped": False, "needs_confirmation": True,
                "message": "Los metadatos sugieren un perfil Log (imagen plana y de poco contraste). Confírmalo y aplica la LUT de conversión que publica el fabricante (archivo .cube) en el color del clip."}  # fmt: skip
    return {"kind": "sdr", "label": "SDR estándar", "tone_mapped": False, "message": ""}


# ---- Presets -----------------------------------------------------------------------------------------------------


def load_presets(builtin_dir: Path, user_dir: Path | None = None) -> list[dict]:
    """Presets de color: incluidos (config/color-presets) y del usuario. Uno inválido se omite sin tumbar al resto."""
    out = []
    for builtin, folder in ((True, builtin_dir), (False, user_dir)):
        if folder is None or not folder.is_dir():
            continue
        for file in sorted(folder.glob("*.json")):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
                validate("color-preset", data)
                model.validate(data["color"])
            except (ValueError, SchemaValidationError, VeditError):
                continue
            out.append({**data, "builtin": builtin})
    return out
