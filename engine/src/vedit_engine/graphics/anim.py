"""Animación de las propiedades de una escena: curvas de keyframes con suavizados.

Misma idea que `vedit_engine.automation` (puntos {t, v, ease}, el valor del tramo lo fija el punto de partida), con
algunas suavizaciones más pensadas para gráficos (rebote al entrar). El dibujo lo hace TypeScript
(`app/ui/src/render/scene/anim.ts`); ambos se prueban con los mismos vectores (`tests/fixtures/scene_cases.json`).
"""

from __future__ import annotations

from .. import automation

# La curva editable («custom», con puntos de control) es solo de los keyframes de clip por ahora.
EASES = (*(e for e in automation.EASES if e != "custom"), "ease_out_back")
_C1 = 1.70158
_C3 = _C1 + 1


def ease(u: float, kind: str) -> float:
    if kind == "ease_out_back":
        return 1 + _C3 * (u - 1) ** 3 + _C1 * (u - 1) ** 2
    return automation.ease(u, kind)


def value_at(points: list[dict], t: float) -> float:
    """Valor de la curva en el instante `t` (flicks desde el inicio de la escena)."""
    if t <= points[0]["t"]:
        return points[0]["v"]
    if t >= points[-1]["t"]:
        return points[-1]["v"]
    lo, hi = 0, len(points) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if points[mid]["t"] <= t:
            lo = mid
        else:
            hi = mid
    a, b = points[lo], points[hi]
    u = (t - a["t"]) / (b["t"] - a["t"])
    return a["v"] + (b["v"] - a["v"]) * ease(u, a.get("ease", "linear"))


def constant_over(points: list[dict], t0: float, t1: float) -> bool:
    """¿La curva tiene el mismo valor durante todo [t0, t1]? (sirve para saber si una escena es estática)."""
    if t0 >= points[-1]["t"] or t1 <= points[0]["t"]:
        return True
    first = value_at(points, t0)
    inside = [p["v"] for p in points if t0 < p["t"] < t1]
    return value_at(points, t1) == first and all(v == first for v in inside)
