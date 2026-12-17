"""LLM over an OpenAI-compatible chat endpoint.

Groq, Google AI Studio (OpenAI-compatible endpoint), OpenRouter and a local
llama.cpp server all speak this shape, so one provider covers every free route
he picks. No key is bundled; without LLM_BASE_URL/LLM_API_KEY this provider
reports itself unavailable and the registry falls back only if told to.
"""
from __future__ import annotations

import time

import httpx

from .base import LLMResult, ProviderUnavailable


class OpenAICompatLLM:
    name = "openai-compatible"
    is_mock = False

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_id = model
        self.timeout = timeout

    def complete(self, messages: list[dict], max_tokens: int = 400, temperature: float = 0.3) -> LLMResult:
        if not (self.base_url and self.api_key and self.model_id):
            raise ProviderUnavailable("LLM_BASE_URL, LLM_API_KEY and LLM_MODEL must all be set")
        started = time.time()
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json={
                    "model": self.model_id,
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                },
            )
        if resp.status_code >= 400:
            raise ProviderUnavailable(f"LLM request failed {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        try:
            text = data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError) as exc:
            raise ProviderUnavailable(f"unexpected LLM response shape: {str(data)[:300]}") from exc
        return LLMResult(
            text=text,
            provider=self.name,
            model=self.model_id,
            is_mock=False,
            latency_s=round(time.time() - started, 2),
            usage=data.get("usage", {}) or {},
        )
