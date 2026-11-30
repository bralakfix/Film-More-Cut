"""Errores con mensaje comprensible para el usuario y detalle técnico separado."""

from __future__ import annotations


class VeditError(Exception):
    def __init__(self, code: str, user_message: str, detail: str | None = None):
        super().__init__(f"[{code}] {user_message}" + (f" — {detail}" if detail else ""))
        self.code = code
        self.user_message = user_message
        self.detail = detail

    def to_dict(self) -> dict:
        return {"code": self.code, "user_message": self.user_message, "detail": self.detail or ""}


class SchemaValidationError(VeditError):
    def __init__(self, schema: str, errors: list[str]):
        super().__init__(
            "schema.invalid",
            f"Los datos no cumplen el esquema «{schema}».",
            "; ".join(errors),
        )
        self.errors = errors
