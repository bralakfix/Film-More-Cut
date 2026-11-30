"""Aprende de las correcciones repetidas: propone reglas, NUNCA las activa.

Una corrección es algo que el usuario cambió frente a lo propuesto o lo habitual (rechazar quitar una muletilla, rechazar un
tipo de gráfico, elegir otra bajada de la música…). Cuando la misma corrección se repite `MIN_COUNT` veces, se crea una regla
en estado «proposed» con la evidencia; solo el usuario puede pasarla a «active» (y elegir su ámbito). Una regla rechazada no
se vuelve a proponer.

Tipos de corrección que entiende (`kind`/`key`):
- `reject:ai_cut` / `filler:<muletilla>`  → ajuste `analysis.keep_fillers` += muletilla
- `reject:graphic` / `<tipo>`             → ajuste `graphics.disabled_kinds` += tipo
- `set:<ajuste>` / `value`                → ese ajuste con el valor que se repite (números dentro de su tolerancia)
"""

from __future__ import annotations

from collections import defaultdict

from .rules import SCOPE_LABEL, SETTINGS, Rule, new_id
from .store import MemoryStore

MIN_COUNT = 3

LIST_RULES = {
    "reject:ai_cut": ("analysis.keep_fillers", "filler:", "No quitar la muletilla «{v}»",
                      "Rechazaste quitar «{v}» {n} veces: la edición con IA la conservará."),
    "reject:graphic": ("graphics.disabled_kinds", "", "No proponer gráficos de tipo «{v}»",
                       "Rechazaste {n} propuestas de este tipo: la IA dejará de sugerirlas."),
}  # fmt: skip


def _suggest_scope(rows: list[dict]) -> tuple[str, str | None]:
    """Ámbito sugerido según dónde ocurrieron las correcciones: un solo proyecto → proyecto; un solo canal → canal; si no, global."""
    projects = {r["project_id"] for r in rows if r["project_id"]}
    channels = {r["channel"] for r in rows if r["channel"]}
    if len(projects) == 1 and len({r["project_id"] for r in rows}) == 1:
        return "project", next(iter(projects))
    if len(channels) == 1 and all(r["channel"] for r in rows):
        return "channel", next(iter(channels))
    return "global", None


def _evidence(rows: list[dict], samples: list | None = None) -> dict:
    return {
        "count": len(rows),
        "projects": sorted({r["project_id"] for r in rows if r["project_id"]}),
        "first": rows[0]["ts"],
        "last": rows[-1]["ts"],
        **({"values": samples} if samples else {}),
    }


def _known(store: MemoryStore) -> list[Rule]:
    return store.list()


def _exists(rules: list[Rule], key: str, value: object) -> bool:
    """¿Ya hay una regla (en cualquier estado) para este ajuste y valor? Así no se repite una propuesta ni se insiste tras rechazarla."""
    for r in rules:
        if r.kind != "setting" or r.key != key:
            continue
        if isinstance(value, list) and isinstance(r.value, list):
            if set(value) <= set(r.value):
                return True
        elif r.value == value:
            return True
        elif isinstance(value, int | float) and isinstance(r.value, int | float):
            tol = SETTINGS[key].tolerance
            if abs(float(value) - float(r.value)) <= tol:
                return True
    return False


def propose(store: MemoryStore, min_count: int = MIN_COUNT) -> list[Rule]:
    """Crea las reglas propuestas que las correcciones sin enlazar justifican. Devuelve las nuevas."""
    rows = store.corrections(unlinked_only=True)
    rules = _known(store)
    created: list[Rule] = []

    # Listas: una regla por (ajuste, valor)
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        spec = LIST_RULES.get(r["kind"])
        if spec and str(r["key"]).startswith(spec[1]):
            grouped[(r["kind"], str(r["key"])[len(spec[1]) :])].append(r)
    for (kind, item), group in grouped.items():
        key, _prefix, title, text = LIST_RULES[kind]
        if len(group) < min_count or item not in SETTINGS[key].choices or _exists(rules, key, [item]):
            continue
        scope, scope_key = _suggest_scope(group)
        rule = Rule(
            id=new_id(), scope=scope, scope_key=scope_key, status="proposed", kind="setting", key=key, value=[item],
            title=title.format(v=item), text=text.format(v=item, n=len(group)), source="learned", evidence=_evidence(group),
        )  # fmt: skip
        store.save(rule)
        store.link_corrections([g["id"] for g in group], rule.id)
        created.append(rule)

    # Valores: «cambié el ajuste X a V» repetido
    by_key: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["kind"].startswith("set:") and r["kind"][4:] in SETTINGS and SETTINGS[r["kind"][4:]].type != "list":
            by_key[r["kind"][4:]].append(r)
    for key, group in by_key.items():
        spec = SETTINGS[key]
        clusters: list[list[dict]] = []
        for r in group:
            for c in clusters:
                a, b = c[0]["value"], r["value"]
                same = abs(float(a) - float(b)) <= spec.tolerance if spec.type == "number" else a == b
                if same:
                    c.append(r)
                    break
            else:
                clusters.append([r])
        for cluster in clusters:
            if len(cluster) < min_count:
                continue
            values = [c["value"] for c in cluster]
            value = round(sum(values) / len(values), 2) if spec.type == "number" else values[0]
            if _exists(rules, key, value):
                continue
            scope, scope_key = _suggest_scope(cluster)
            shown = f"{value:g}" if spec.type == "number" else str(value)
            rule = Rule(
                id=new_id(), scope=scope, scope_key=scope_key, status="proposed", kind="setting", key=key, value=value,
                title=f"{spec.label}: {shown}",
                text=f"Cambiaste «{spec.label}» a {shown} {len(cluster)} veces. ¿Quieres que sea tu valor habitual"
                f" ({SCOPE_LABEL[scope].lower()})?",
                source="learned", evidence=_evidence(cluster, values),
            )  # fmt: skip
            store.save(rule)
            store.link_corrections([c["id"] for c in cluster], rule.id)
            created.append(rule)
            rules.append(rule)
    return created
