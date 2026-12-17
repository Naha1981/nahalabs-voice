"""A chain of language-model providers that fails over automatically.

Why a chain: each free tier runs dry on its own schedule. A voice turn that dies because one
provider returned 429 is a customer left without an answer, so the turn moves to the next
provider instead of failing.

Order and why (free tiers only, no card anywhere):
  1. Groq      fastest tokens per second of the three, so a caller waits least; its own table
               lists 280-1000 t/s on the models used here.
  2. Google    frontier quality with a per-project daily free quota; slower than Groq but a
               large daily budget, so it is the second engine rather than the first.
  3. OpenRouter free models share one global pool with request caps and 429s, so it is the
               safety net at the end, not a primary.

Within one provider several models are tried before moving on, so a model that is retired or
not on the free tier costs one attempt instead of the whole provider.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import httpx

from .base import LLMResult, ProviderUnavailable

log = logging.getLogger("nahalabs.llm_chain")

# Errors that mean "this provider cannot answer now, try the next one".
RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}


@dataclass
class ChainLink:
    provider: str
    base_url: str
    api_key: str
    model: str
    timeout: float = 45.0
    extra_headers: dict = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass
class Attempt:
    provider: str
    model: str
    ok: bool
    latency_ms: int
    http_status: int | None = None
    error_kind: str = ""
    detail: str = ""

    def as_dict(self) -> dict:
        return {"provider": self.provider, "model": self.model, "ok": self.ok,
                "latency_ms": self.latency_ms, "http_status": self.http_status,
                "error_kind": self.error_kind, "detail": self.detail[:200]}


class LLMChain:
    """Implements the same complete() interface as every other provider."""

    name = "llm-chain"
    is_mock = False

    def __init__(self, links: list[ChainLink], transport: httpx.BaseTransport | None = None):
        if not links:
            raise ProviderUnavailable("the provider chain is empty: no API key is configured")
        self.links = links
        self.transport = transport
        self.model_id = ",".join(link.label for link in links)

    def complete(self, messages: list[dict], max_tokens: int = 400, temperature: float = 0.3) -> LLMResult:
        attempts: list[Attempt] = []
        for index, link in enumerate(self.links):
            started = time.time()
            try:
                text, usage = self._call(link, messages, max_tokens, temperature)
            except ProviderUnavailable as exc:
                attempts.append(Attempt(link.provider, link.model, False,
                                        int((time.time() - started) * 1000),
                                        getattr(exc, "http_status", None),
                                        getattr(exc, "error_kind", "unavailable"), str(exc)))
                log.warning("llm.chain provider=%s model=%s failed kind=%s; trying next",
                            link.provider, link.model, getattr(exc, "error_kind", "unavailable"))
                continue
            latency = int((time.time() - started) * 1000)
            attempts.append(Attempt(link.provider, link.model, True, latency))
            log.info("llm.answered provider=%s model=%s latency_ms=%d attempt=%d fallback=%s",
                     link.provider, link.model, latency, index + 1, index > 0)
            return LLMResult(
                text=text, provider=link.provider, model=link.model, is_mock=False,
                latency_s=round(latency / 1000, 2), usage=usage or {},
                attempts=[a.as_dict() for a in attempts],
                fallback_used=index > 0,
                answered_by=link.label,
            )
        summary = "; ".join(f"{a.provider}:{a.model} {a.error_kind} {a.http_status or ''}".strip()
                            for a in attempts)
        log.error("llm.chain exhausted all providers: %s", summary)
        raise ProviderUnavailable(f"every provider in the chain failed: {summary}")

    def _call(self, link: ChainLink, messages: list[dict], max_tokens: int,
              temperature: float) -> tuple[str, dict]:
        headers = {"Authorization": f"Bearer {link.api_key}", "Content-Type": "application/json",
                   **link.extra_headers}
        body = {"model": link.model, "messages": messages, "max_tokens": max_tokens,
                "temperature": temperature}
        try:
            with httpx.Client(transport=self.transport, timeout=link.timeout) as client:
                resp = client.post(f"{link.base_url.rstrip('/')}/chat/completions",
                                   headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise _fail("timeout", None, f"{type(exc).__name__}: {exc}") from exc
        except httpx.HTTPError as exc:
            raise _fail("connection", None, f"{type(exc).__name__}: {exc}") from exc

        if resp.status_code >= 400:
            kind = "rate_limit" if resp.status_code == 429 else (
                "server" if resp.status_code in RETRYABLE_STATUS else "client")
            raise _fail(kind, resp.status_code, resp.text[:300])
        try:
            data = resp.json()
            text = data["choices"][0]["message"]["content"].strip()
        except (ValueError, KeyError, IndexError) as exc:
            raise _fail("bad_response", resp.status_code, str(data)[:200]) from exc
        if not text:
            raise _fail("empty", resp.status_code, "the provider returned an empty answer")
        return text, data.get("usage", {}) or {}


def _fail(kind: str, status: int | None, detail: str) -> ProviderUnavailable:
    error = ProviderUnavailable(detail)
    error.error_kind = kind  # type: ignore[attr-defined]
    error.http_status = status  # type: ignore[attr-defined]
    return error


def build_chain(keys: dict, transport: httpx.BaseTransport | None = None) -> LLMChain:
    """Build the chain from whatever keys exist. Missing keys are skipped, never faked."""
    groq, google, openrouter = keys.get("groq", ""), keys.get("google", ""), keys.get("openrouter", "")
    links: list[ChainLink] = []
    if groq:
        for model in keys.get("groq_models") or ["openai/gpt-oss-120b"]:
            links.append(ChainLink("groq", "https://api.groq.com/openai/v1", groq, model))
    if google:
        for model in keys.get("google_models") or ["gemini-3.1-flash-lite"]:
            links.append(ChainLink("google", "https://generativelanguage.googleapis.com/v1beta/openai",
                                   google, model))
    if openrouter:
        for model in keys.get("openrouter_models") or ["google/gemma-4-31b-it:free"]:
            links.append(ChainLink("openrouter", "https://openrouter.ai/api/v1", openrouter, model,
                                   extra_headers={"HTTP-Referer": "https://voice.nahalabs.co.za",
                                                  "X-Title": "NahaLabs Voice"}))
    if not links:
        raise ProviderUnavailable("no provider key is configured")
    return LLMChain(links, transport=transport)
