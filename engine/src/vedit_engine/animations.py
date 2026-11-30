"""Animaciones de entrada, salida y bucle de un clip (ADR-0018).

Un preset describe curvas en tiempo normalizado (`u` de 0 a 1 dentro de su tramo). Al aplicarlo, el clip guarda una
copia en `clip.animations[in|out|loop]` y sus curvas se convierten en keyframes de `automation`: así la vista previa y
la exportación las dibujan con el mismo código que cualquier keyframe, sin un motor nuevo.

- `x`, `y` y `rotation` se SUMAN al valor del clip; `opacity` y `zoom` lo MULTIPLICAN.
- El valor del clip en cada instante es el de sus keyframes propios (`animations.base`) o, si no tiene, su valor fijo.
  Dentro del tramo de una animación ese valor se toma solo en los puntos del preset: los keyframes propios que caen
  dentro del tramo no se conservan tal cual (límite conocido, ver el ADR).
- Una entrada termina en el valor neutro (0 al sumar, 1 al multiplicar), una salida empieza en él y un bucle empieza y
  termina en él. Así no hay saltos entre tramos.
- Si la entrada y la salida no caben en el clip, se acortan en la misma proporción hasta tocarse.
- El bucle ocupa lo que queda entre la entrada y la salida, con un número entero de ciclos: el periodo se estira o
  encoge un poco para que el último termine justo donde empieza la salida.
- `zoom` no baja de 1: FFmpeg no cambia de tamaño un fotograma a mitad de clip. Por eso no hay animaciones que
  encojan el clip.
"""

from __future__ import annotations

import json
from pathlib import Path

from vedit_core import timebase as tb
from vedit_core.errors import SchemaValidationError, VeditError
from vedit_core.schemas import validate as validate_schema

from . import automation

F = tb.FLICKS_PER_SECOND
SLOTS = ("in", "out", "loop")
SLOT_NAMES = {"in": "entrada", "out": "salida", "loop": "bucle"}
ADD, MUL = "add", "mul"
MODE = {"x": ADD, "y": ADD, "rotation": ADD, "opacity": MUL, "zoom": MUL}
NEUTRAL = {ADD: 0.0, MUL: 1.0}
DEFAULT = {"x": 0.0, "y": 0.0, "rotation": 0.0, "opacity": 1.0, "zoom": 1.0}
# Rango del factor o del desplazamiento de cada parámetro dentro de un preset.
FACTOR_RANGE = {"opacity": (0.0, 1.0), "zoom": (1.0, 10.0)}
OFFSET_RANGE = {"x": (-2.0, 2.0), "y": (-2.0, 2.0), "rotation": (-3600.0, 3600.0)}
MIN_DURATION = F // 10  # 0,1 s
MAX_DURATION = 10 * F
MAX_CYCLES = 300  # un bucle de 0,2 s en un clip de 1 min


class AnimationError(VeditError):
    pass


def _fail(code: str, message: str) -> AnimationError:
    return AnimationError(f"animation.{code}", message)


# ---- Presets -------------------------------------------------------------------------------------------------------


def check_preset(preset: dict) -> None:
    """Valida un preset: esquema y reglas de continuidad (lanza AnimationError)."""
    try:
        validate_schema("animation-preset", preset)
    except SchemaValidationError as exc:
        raise _fail("bad_preset", "El preset de animación no es válido: " + "; ".join(exc.errors[:3])) from exc
    kind = preset["kind"]
    for param, curve in preset["tracks"].items():
        us = [p["u"] for p in curve]
        if us[0] != 0 or us[-1] != 1 or any(b <= a for a, b in zip(us, us[1:], strict=False)):
            raise _fail("bad_preset", f"La curva de «{param}» debe ir de u = 0 a u = 1 en orden creciente.")
        lo, hi = FACTOR_RANGE.get(param) or OFFSET_RANGE[param]
        if any(not lo <= p["v"] <= hi for p in curve):
            raise _fail("bad_preset", f"Los valores de «{param}» deben estar entre {lo:g} y {hi:g}.")
        neutral = NEUTRAL[MODE[param]]
        first, last = curve[0]["v"], curve[-1]["v"]
        if kind == "in" and last != neutral:
            raise _fail("bad_preset", f"Una entrada debe terminar en el valor neutro de «{param}» ({neutral:g}).")
        if kind == "out" and first != neutral:
            raise _fail("bad_preset", f"Una salida debe empezar en el valor neutro de «{param}» ({neutral:g}).")
        if kind == "loop" and (first != neutral or last != neutral):
            raise _fail("bad_preset", f"Un bucle debe empezar y terminar en el valor neutro de «{param}» ({neutral:g}).")
        if any(p.get("ease") == "custom" and "curve" not in p for p in curve):
            raise _fail("bad_preset", f"Un punto de «{param}» con curva editable no trae su curva.")


def load_presets(folder: Path) -> list[dict]:
    """Presets incluidos, ordenados por tipo y nombre. Uno inválido se omite sin tumbar al resto."""
    out = []
    if folder.is_dir():
        for file in sorted(folder.glob("*.json")):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
                check_preset(data)
            except (ValueError, VeditError):
                continue
            out.append(data)
    order = {k: i for i, k in enumerate(SLOTS)}
    return sorted(out, key=lambda p: (order[p["kind"]], p["name"]))


def make_slot(preset: dict, duration: int | None = None) -> dict:
    """Lo que guarda el clip: una copia del preset con la duración elegida (en flicks)."""
    check_preset(preset)
    d = round(preset["default_duration"] * F) if duration is None else duration
    if not isinstance(d, int) or isinstance(d, bool) or not MIN_DURATION <= d <= MAX_DURATION:
        raise _fail("bad_duration", "La duración de una animación debe estar entre 0,1 y 10 segundos.")
    return {"preset": preset["id"], "name": preset["name"], "duration": d, "tracks": json.loads(json.dumps(preset["tracks"]))}


# ---- Del preset a keyframes ----------------------------------------------------------------------------------------


def animated_params(anims: dict | None) -> set[str]:
    return {p for s in SLOTS if anims and s in anims for p in anims[s]["tracks"]}


def windows(anims: dict, duration: int) -> dict[str, tuple[int, int]]:
    """Tramo de cada animación en el clip (flicks desde su inicio)."""
    d_in = anims["in"]["duration"] if "in" in anims else 0
    d_out = anims["out"]["duration"] if "out" in anims else 0
    if d_in + d_out > duration:  # no caben: se acortan en la misma proporción hasta tocarse
        d_in = duration * d_in // (d_in + d_out)
        d_out = duration - d_in
    out: dict[str, tuple[int, int]] = {}
    if "in" in anims and d_in > 0:
        out["in"] = (0, d_in)
    if "out" in anims and d_out > 0:
        out["out"] = (duration - d_out, duration)
    if "loop" in anims and duration - d_out - d_in > 0:
        out["loop"] = (d_in, duration - d_out)
    return out


def _combine(param: str, base: float, v: float) -> float:
    value = base + v if MODE[param] == ADD else base * v
    lo, hi = automation.PARAMS[param]
    return min(hi, max(lo, value))


def _segment_points(param: str, curve: list[dict], a: int, b: int, base) -> list[dict]:
    pts = []
    for p in curve:
        t = a + round(p["u"] * (b - a))
        pt = {"t": t, "v": _combine(param, base(t), p["v"]), "ease": p.get("ease", "linear")}
        if "curve" in p:
            pt["curve"] = list(p["curve"])
        pts.append(pt)
    return pts


def resolve(clip: dict) -> dict[str, list[dict]]:
    """Keyframes de cada parámetro animado del clip: los propios fuera de los tramos animados más los del preset."""
    anims = clip.get("animations") or {}
    duration = clip["duration"]
    spans = windows(anims, duration)
    base_auto = anims.get("base") or {}
    fixed = clip.get("params") or {}
    out: dict[str, list[dict]] = {}
    for param in sorted(animated_params(anims)):
        own = base_auto.get(param) or []

        def base(t: int, own=own, param=param) -> float:
            return automation.value_at(own, t) if own else float(fixed.get(param, DEFAULT[param]))

        mine = [(slot, spans[slot]) for slot in SLOTS if slot in spans and param in anims[slot]["tracks"]]
        pts = [p for p in own if not any(a < p["t"] < b for _, (a, b) in mine)]
        for slot, (a, b) in mine:
            curve = anims[slot]["tracks"][param]
            if slot != "loop":
                pts += _segment_points(param, curve, a, b, base)
                continue
            period = anims[slot]["duration"]
            cycles = max(1, round((b - a) / period))
            if cycles > MAX_CYCLES:
                raise _fail("too_many_cycles", f"El bucle se repetiría {cycles} veces: alarga su ciclo.")
            for k in range(cycles):
                pts += _segment_points(param, curve, a + (b - a) * k // cycles, a + (b - a) * (k + 1) // cycles, base)
        by_t: dict[int, dict] = {}
        for p in pts:  # en los bordes entre tramos coinciden dos puntos con el mismo valor (neutro): se queda uno
            by_t[p["t"]] = p
        merged = [by_t[t] for t in sorted(by_t)]
        if len(merged) > automation.MAX_POINTS:
            raise _fail("too_many_points", "La animación genera demasiados keyframes para este clip.")
        out[param] = merged
    return out


def refresh(clip: dict) -> None:
    """Vuelve a generar los keyframes de las animaciones del clip (tras recortar, dividir o cambiar la duración)."""
    anims = clip.get("animations")
    if not anims:
        return
    auto = dict(clip.get("automation") or {})
    if not any(s in anims for s in SLOTS):  # no debería pasar (`set_slot` lo evita): se devuelven los keyframes propios
        auto.update(anims.get("base") or {})
        clip.pop("animations")
        if auto:
            clip["automation"] = auto
        return
    for param, pts in resolve(clip).items():
        if pts:
            auto[param] = pts
        else:
            auto.pop(param, None)
    if auto:
        clip["automation"] = auto
    else:
        clip.pop("automation", None)


def set_slot(clip: dict, slot: str, value: dict | None) -> None:
    """Pone (o quita, con None) una animación y deja los keyframes al día."""
    anims = dict(clip.get("animations") or {})
    base = dict(anims.get("base") or {})
    before = animated_params(anims)
    if value is None:
        anims.pop(slot, None)
    else:
        auto = clip.get("automation") or {}
        for param in value["tracks"]:
            if param not in before and param not in base and auto.get(param):
                base[param] = auto[param]  # keyframes propios del usuario: se guardan para respetarlos
        anims[slot] = value
    after = animated_params(anims)
    auto = dict(clip.get("automation") or {})
    for param in before - after:  # ya no lo anima nada: vuelven los keyframes propios (o ninguno)
        if base.get(param):
            auto[param] = base.pop(param)
        else:
            auto.pop(param, None)
            base.pop(param, None)
    if auto:
        clip["automation"] = auto
    else:
        clip.pop("automation", None)
    if not any(s in anims for s in SLOTS):
        clip.pop("animations", None)
        return
    anims["base"] = base
    if not base:
        anims.pop("base")
    clip["animations"] = anims
    refresh(clip)


def slice_base(clip: dict, start: int, end: int) -> None:
    """Como `automation.slice_points` para los keyframes propios guardados en `animations.base`."""
    anims = clip.get("animations")
    if not anims or not anims.get("base"):
        return
    sliced = {k: automation.slice_points(v, start, end) for k, v in anims["base"].items()}
    sliced = {k: v for k, v in sliced.items() if v}
    if sliced:
        anims["base"] = sliced
    else:
        anims.pop("base")
