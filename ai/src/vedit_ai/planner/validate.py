"""Validación de un EditPlan: esquema + reglas semánticas.

Reglas semánticas (spec §Fase 4): cada cambio tiene motivo, confianza y referencia al tiempo de origen; ningún corte cae
dentro de una palabra que se conserva; los cambios no se solapan; las dependencias existen y no forman ciclos.
"""

from __future__ import annotations

from bisect import bisect_left

from vedit_ai.analysis import Transcript
from vedit_core.errors import SchemaValidationError, VeditError
from vedit_core.schemas import validate

TOLERANCE = 1000  # flicks (~1,4 µs): redondeos enteros, no tolerancia real
MAJORITY = 0.5  # una palabra que el cambio cubre en más de la mitad se considera «quitada» (no «cortada»)


def plan_problems(plan: dict, tr: Transcript | None = None, frame: int = 0, duration: int | None = None) -> list[str]:
    problems: list[str] = []
    try:
        validate("edit-plan", plan)
    except SchemaValidationError as exc:
        return [f"esquema: {e}" for e in exc.errors[:10]]
    ops = plan["operations"]
    ids = [o["id"] for o in ops]
    if len(set(ids)) != len(ids):
        problems.append("hay identificadores de cambio repetidos")
    by_id = {o["id"]: o for o in ops}
    media_id = plan.get("media_id")
    spans = []
    for o in ops:
        oid = o["id"]
        if o["op"] != "remove_range":
            problems.append(f"{oid}: la operación «{o['op']}» no está disponible todavía")
            continue
        ref = o.get("source_ref")
        if not ref:
            problems.append(f"{oid}: falta la referencia al tiempo de origen")
            continue
        if media_id and ref["media_id"] != media_id:
            problems.append(f"{oid}: pertenece a otro medio")
        start, end = ref["start"], ref["end"]
        limit = duration if duration is not None else (tr.duration if tr else None)
        if start < 0 or end <= start or (limit and end > limit + TOLERANCE):
            problems.append(f"{oid}: el rango {start}–{end} no es válido para el medio")
        if frame and end - start < frame:
            problems.append(f"{oid}: dura menos de un fotograma")
        spans.append((start, end, oid))
    spans.sort()
    for (_s1, e1, id1), (s2, _e2, id2) in zip(spans, spans[1:], strict=False):
        if s2 < e1 - TOLERANCE:
            problems.append(f"{id1} y {id2} se solapan")

    for o in ops:
        for dep in o.get("depends_on", []):
            if dep not in by_id:
                problems.append(f"{o['id']}: depende de un cambio que no existe ({dep})")
    # Dependencias sin ciclos (recorrido en profundidad)
    state: dict[str, int] = {}

    def visit(node: str, trail: tuple[str, ...]) -> None:
        if state.get(node) == 2 or node not in by_id:
            return
        if state.get(node) == 1:
            problems.append("las dependencias forman un ciclo: " + " → ".join((*trail, node)))
            return
        state[node] = 1
        for dep in by_id[node].get("depends_on", []):
            visit(dep, (*trail, node))
        state[node] = 2

    for oid in by_id:
        visit(oid, ())

    if tr is not None and tr.words:
        starts = [w.start for w in tr.words]
        known = {w.id: w for w in tr.words}
        removed_by = {o["id"]: set(o.get("params", {}).get("word_ids", [])) for o in ops}
        for start, end, oid in spans:
            for boundary, name in ((start, "inicio"), (end, "final")):
                k = bisect_left(starts, boundary)
                for w in tr.words[max(0, k - 2) : k + 1]:
                    if w.id in removed_by[oid]:
                        continue  # palabra que este cambio quita: un resto de menos de un fotograma no es un corte
                    if w.start + TOLERANCE < boundary < w.end - TOLERANCE:
                        covered = max(0, min(end, w.end) - max(start, w.start))
                        if covered <= MAJORITY * w.duration:
                            problems.append(
                                f"{oid}: el {name} del corte cae dentro de la palabra «{w.text}» que se conserva"
                            )
            for wid in removed_by[oid]:
                w = known.get(wid)
                if w is None:
                    problems.append(f"{oid}: cita una palabra que no existe ({wid})")
                    continue
                covered = max(0, min(end, w.end) - max(start, w.start))
                if covered < MAJORITY * w.duration and w.duration >= max(frame, 1):
                    problems.append(f"{oid}: no llega a cubrir la palabra «{w.text}» que dice quitar")
    return problems


def ensure_valid(plan: dict, tr: Transcript | None = None, frame: int = 0, duration: int | None = None) -> None:
    problems = plan_problems(plan, tr, frame, duration)
    if problems:
        raise VeditError("plan.invalid", "El plan de edición no es válido.", "; ".join(problems[:6]))
