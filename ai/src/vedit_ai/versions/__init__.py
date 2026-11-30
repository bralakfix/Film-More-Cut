"""Versiones alternativas automáticas (Fase 9): una versión corta (a una duración objetivo) o limpia del montaje."""

from .generate import DroppedSentence, VersionResult, generate
from .scoring import STOPWORDS, heuristic_score, rate_with_llm

__all__ = ["STOPWORDS", "DroppedSentence", "VersionResult", "generate", "heuristic_score", "rate_with_llm"]
