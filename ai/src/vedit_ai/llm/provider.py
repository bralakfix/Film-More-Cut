"""Cliente del servidor local: una conversación con salida restringida por JSON Schema (gramática en llama.cpp)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from vedit_core.errors import VeditError

from .runtime import LlamaServer


class LLMProvider:
    """Proveedor de modelo de lenguaje local. Sustituible por otro que implemente `chat_json`."""

    def __init__(self, server: LlamaServer, model_id: str):
        self.server = server
        self.model_id = model_id
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.generation_s = 0.0

    def chat_json(
        self,
        system: str,
        user: str,
        schema: dict,
        *,
        name: str = "respuesta",
        max_tokens: int = 1500,
        temperature: float = 0.1,
        seed: int = 7,
    ) -> dict:
        body = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "seed": seed,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}},
            "chat_template_kwargs": {"enable_thinking": False},  # Qwen3: sin «pensar» en voz alta, solo la respuesta
        }
        req = urllib.request.Request(
            f"{self.server.base_url}/v1/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                data = json.loads(r.read())
        except (urllib.error.URLError, OSError, ConnectionError) as exc:
            raise VeditError("llm.request_failed", "El modelo de lenguaje no respondió.", str(exc)) from exc
        self.generation_s += time.perf_counter() - t0
        self.calls += 1
        usage = data.get("usage") or {}
        self.prompt_tokens += usage.get("prompt_tokens", 0)
        self.completion_tokens += usage.get("completion_tokens", 0)
        text = data["choices"][0]["message"].get("content") or ""
        if data["choices"][0].get("finish_reason") == "length":
            raise VeditError("llm.truncated", "La respuesta del modelo de lenguaje se cortó por ser demasiado larga.")
        try:
            return json.loads(text)
        except ValueError as exc:
            raise VeditError(
                "llm.bad_output", "El modelo de lenguaje devolvió una respuesta que no es JSON.", text[:200]
            ) from exc

    def stats(self) -> dict:
        tps = self.completion_tokens / self.generation_s if self.generation_s else 0.0
        return {
            "model_id": self.model_id,
            "calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "generation_s": round(self.generation_s, 1),
            "tokens_per_s": round(tps, 1),
            "load_s": round(self.server.started_in_s, 1),
            "ctx": self.server.ctx,
            "gpu_layers": self.server.gpu_layers,
        }
