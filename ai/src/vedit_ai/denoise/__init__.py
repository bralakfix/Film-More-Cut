"""Reducción de ruido por modelo (Fase 9b): DeepFilterNet3. Local, sin red."""

from .deepfilter import DEFAULT_ATTEN_DB, MAX_ATTEN_DB, MIN_ATTEN_DB, denoise_media, wav_seconds

__all__ = ["DEFAULT_ATTEN_DB", "MAX_ATTEN_DB", "MIN_ATTEN_DB", "denoise_media", "wav_seconds"]
