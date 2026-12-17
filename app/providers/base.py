"""Provider interfaces. The application talks to these and never to a model directly."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable


class ProviderUnavailable(RuntimeError):
    """Raised when a provider cannot run: missing access, missing weights, wrong environment."""


@dataclass
class ASRResult:
    text: str
    provider: str
    model: str
    is_mock: bool
    language: str = "sot"
    duration_s: float = 0.0
    latency_s: float = 0.0
    confidence: float | None = None
    segments: list[dict] = field(default_factory=list)


@dataclass
class TTSResult:
    audio_path: Path
    sample_rate: int
    provider: str
    model: str
    is_mock: bool
    voice: str = "default"
    duration_s: float = 0.0
    latency_s: float = 0.0


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    is_mock: bool
    latency_s: float = 0.0
    usage: dict = field(default_factory=dict)
    attempts: list = field(default_factory=list)  # one entry per provider tried, in order
    fallback_used: bool = False
    answered_by: str = ""


@runtime_checkable
class ASRProvider(Protocol):
    name: str
    model_id: str
    is_mock: bool

    def transcribe(self, audio_path: Path, language: str = "sot") -> ASRResult: ...


@runtime_checkable
class TTSProvider(Protocol):
    name: str
    model_id: str
    is_mock: bool

    def synthesize(self, text: str, out_path: Path, voice: str = "default") -> TTSResult: ...


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    model_id: str
    is_mock: bool

    def complete(self, messages: list[dict], max_tokens: int = 400, temperature: float = 0.3) -> LLMResult: ...
