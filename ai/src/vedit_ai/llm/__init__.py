"""Modelos de lenguaje locales (M08): servidor llama.cpp gestionado, proveedor con salida estructurada y tareas."""

from .provider import LLMProvider
from .runtime import LlamaServer

__all__ = ["LLMProvider", "LlamaServer"]
