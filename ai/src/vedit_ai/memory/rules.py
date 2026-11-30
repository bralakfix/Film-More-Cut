"""Reglas de la memoria de estilo (M15): modelo, validación y formato Markdown legible.

Cada regla es un archivo `.md` que se puede leer y editar a mano: un bloque de cabecera (`clave: valor`, con los valores en
JSON) y debajo el título y la explicación en texto libre. Esos archivos son la fuente de verdad; el índice de SQLite se
reconstruye a partir de ellos.

    ---
    id: r-1a2b3c4d
    scope: global
    status: active
    kind: setting
    key: audio.duck_db
    value: -18
    source: learned
    created: 2026-10-22T10:00:00+00:00
    ---
    # Bajar más la música bajo la voz

    Corregiste 3 veces la bajada de la música a −18 dB.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from vedit_core.errors import VeditError

SCOPES = ("global", "channel", "project", "once", "experimental")
SCOPE_LABEL = {
    "global": "Global",
    "channel": "Canal o tipo de video",
    "project": "Proyecto",
    "once": "Solo esta vez",
    "experimental": "Experimental",
}
STATUSES = ("proposed", "active", "disabled", "used", "rejected")
KINDS = ("setting", "instruction")
SOURCES = ("user", "learned")
MAX_INSTRUCTION = 600

FILLER_KINDS = ["vacilación", "ah", "este", "o sea", "pues", "bueno", "coletilla"]
GRAPHIC_KINDS = ["number", "steps", "compare", "intro", "definition", "highlight"]


@dataclass(frozen=True)
class Setting:
    label: str
    type: str  # number | choice | text | list
    lo: float | None = None
    hi: float | None = None
    choices: tuple[str, ...] = ()
    tolerance: float = 0.0  # dos valores numéricos más cerca que esto cuentan como «el mismo» al aprender

    def check(self, value: object) -> object:
        if self.type == "number":
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise VeditError("memory.bad_value", f"«{self.label}» debe ser un número.")
            if (self.lo is not None and value < self.lo) or (self.hi is not None and value > self.hi):
                raise VeditError("memory.bad_value", f"«{self.label}» debe estar entre {self.lo:g} y {self.hi:g}.")
            return float(value)
        if self.type == "choice":
            if value not in self.choices:
                raise VeditError("memory.bad_value", f"«{self.label}» debe ser una de: {', '.join(self.choices)}.")
            return value
        if self.type == "text":
            if not isinstance(value, str) or not value.strip() or len(value) > 80:
                raise VeditError("memory.bad_value", f"«{self.label}» debe ser un texto corto.")
            return value.strip()
        if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
            raise VeditError("memory.bad_value", f"«{self.label}» debe ser una lista de opciones.")
        allowed = self.choices
        bad = [v for v in value if allowed and v not in allowed]
        if bad:
            raise VeditError("memory.bad_value", f"«{self.label}»: opción desconocida «{bad[0]}».")
        return sorted(dict.fromkeys(value))


# Ajustes que la memoria puede cambiar y que el editor consulta (clave → especificación).
SETTINGS: dict[str, Setting] = {
    "analysis.preset": Setting("Nivel de la edición con IA", "choice", choices=("conservative", "balanced", "tight")),
    "analysis.min_pause_s": Setting("Pausa mínima a acortar (s)", "number", 0.2, 5, tolerance=0.1),
    "analysis.keep_pause_s": Setting("Pausa que se conserva (s)", "number", 0.05, 2, tolerance=0.05),
    "analysis.keep_fillers": Setting("Muletillas que NO se quitan", "list", choices=tuple(FILLER_KINDS)),
    "audio.duck_db": Setting("Bajada de la música bajo la voz (dB)", "number", -40, -3, tolerance=1.0),
    "audio.loudness_lufs": Setting("Sonoridad objetivo (LUFS)", "number", -40, -5, tolerance=0.5),
    "captions.preset": Setting("Estilo de subtítulos", "text"),
    "captions.position": Setting("Posición de los subtítulos", "choice", choices=("bottom", "middle", "top")),
    "graphics.disabled_kinds": Setting("Gráficos que la IA no propone", "list", choices=tuple(GRAPHIC_KINDS)),
    "feedback.confirm_destructive_over_s": Setting(
        "Confirmar cambios que quitan más de (s)", "number", 0, 60, tolerance=0.5
    ),
}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def new_id() -> str:
    return "r-" + uuid.uuid4().hex[:8]


@dataclass
class Rule:
    id: str
    scope: str
    status: str
    kind: str
    title: str = ""
    text: str = ""
    key: str | None = None
    value: object = None
    scope_key: str | None = None  # canal (slug), id de proyecto o id del comentario/propuesta («solo esta vez»)
    source: str = "user"
    created: str = field(default_factory=_now)
    updated: str = field(default_factory=_now)
    approved: str | None = None
    evidence: dict | None = None

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


def validate_rule(rule: Rule) -> Rule:
    """Comprueba la regla y deja su valor normalizado. Lanza un error comprensible si algo no cuadra."""
    if not re.match(r"^r-[a-z0-9]{4,16}$", rule.id):
        raise VeditError("memory.bad_rule", "El id de la regla no es válido (p. ej. r-1a2b3c4d).")
    if rule.scope not in SCOPES:
        raise VeditError("memory.bad_rule", f"Ámbito desconocido: {rule.scope}.")
    if rule.status not in STATUSES:
        raise VeditError("memory.bad_rule", f"Estado desconocido: {rule.status}.")
    if rule.kind not in KINDS:
        raise VeditError("memory.bad_rule", f"Tipo de regla desconocido: {rule.kind}.")
    if rule.source not in SOURCES:
        raise VeditError("memory.bad_rule", f"Origen desconocido: {rule.source}.")
    if rule.scope in ("channel", "project") and not rule.scope_key:
        raise VeditError("memory.bad_rule", "Una regla de canal o de proyecto necesita indicar cuál (scope_key).")
    if rule.kind == "setting":
        spec = SETTINGS.get(rule.key or "")
        if spec is None:
            raise VeditError("memory.bad_rule", f"Ajuste desconocido: «{rule.key}».")
        rule.value = spec.check(rule.value)
    else:
        rule.key, rule.value = None, None
        if not rule.text.strip() or len(rule.text) > MAX_INSTRUCTION:
            raise VeditError(
                "memory.bad_rule", f"Una instrucción debe tener texto (máximo {MAX_INSTRUCTION} caracteres)."
            )
    return rule


# ---- Markdown -------------------------------------------------------------------------------------------------------

_SIMPLE = re.compile(r"^[A-Za-z0-9_.:+-]+$")
HEADER_KEYS = (
    "id",
    "scope",
    "scope_key",
    "status",
    "kind",
    "key",
    "value",
    "source",
    "created",
    "updated",
    "approved",
    "evidence",
)


def _dump(value: object) -> str:
    if (
        isinstance(value, str)
        and _SIMPLE.match(value)
        and value not in ("null", "true", "false")
        and not re.match(r"^-?\d", value)
    ):
        return value
    return json.dumps(value, ensure_ascii=False)


def _load(raw: str) -> object:
    raw = raw.strip()
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def to_markdown(rule: Rule) -> str:
    lines = ["---"]
    for key in HEADER_KEYS:
        value = getattr(rule, key if key != "approved" else "approved")
        if value is None and key in ("scope_key", "key", "value", "approved", "evidence"):
            continue
        lines.append(f"{key}: {_dump(value)}")
    lines.append("---")
    body = f"# {rule.title or rule.key or 'Regla'}\n"
    if rule.text.strip():
        body += "\n" + rule.text.strip() + "\n"
    return "\n".join(lines) + "\n" + body


def from_markdown(text: str) -> Rule:
    """Lee un archivo de regla. Lanza VeditError si le falta la cabecera o algún dato necesario."""
    text = text.lstrip("﻿").replace("\r\n", "\n")
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        raise VeditError("memory.bad_file", "El archivo no empieza con la cabecera «---» de la regla.")
    header: dict[str, object] = {}
    for line in m.group(1).split("\n"):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise VeditError("memory.bad_file", f"Línea de cabecera sin «:»: {line.strip()[:60]}")
        k, v = line.split(":", 1)
        header[k.strip()] = _load(v)
    body = m.group(2).strip("\n")
    title = ""
    tm = re.match(r"^#\s+(.*?)\n+(.*)$", body, re.S) or re.match(r"^#\s+(.*)$", body, re.S)
    if tm:
        title = tm.group(1).strip()
        body = tm.group(2).strip() if tm.lastindex and tm.lastindex > 1 else ""
    missing = [k for k in ("id", "scope", "status", "kind") if k not in header]
    if missing:
        raise VeditError("memory.bad_file", f"Falta en la cabecera: {', '.join(missing)}.")
    unknown = set(header) - set(HEADER_KEYS)
    if unknown:
        raise VeditError("memory.bad_file", f"Clave desconocida en la cabecera: {sorted(unknown)[0]}.")
    rule = Rule(
        id=str(header["id"]), scope=str(header["scope"]), status=str(header["status"]), kind=str(header["kind"]),
        title=title, text=body.strip(), key=header.get("key"), value=header.get("value"),
        scope_key=header.get("scope_key"), source=str(header.get("source", "user")),
        created=str(header.get("created") or _now()), updated=str(header.get("updated") or _now()),
        approved=header.get("approved"), evidence=header.get("evidence"),
    )  # fmt: skip
    return validate_rule(rule)
