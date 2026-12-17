"""Provider selection from settings. One place decides what is real and what is mock."""
from __future__ import annotations

from app.config import settings

from .asr_dsfsi import DsfsiWhisperASR
from .asr_sunbird import SunbirdASR
from .base import ProviderUnavailable
from .llm_openai_compat import OpenAICompatLLM
from .mock import MockASR, MockLLM, MockTTS
from .tts_simba import SimbaTTS
from .tts_sunbird import SunbirdPocketTTS


def get_asr_provider(name: str | None = None):
    name = (name or settings.asr_provider).lower()
    if name in ("dsfsi", "whisper", "whisper-small-sot"):
        return DsfsiWhisperASR(settings.asr_model_id)
    if name == "sunbird":
        return SunbirdASR(settings.sunbird_asr_model_id, hf_token=settings.hf_token)
    if name == "mock":
        return MockASR()
    raise ProviderUnavailable(f"unknown ASR_PROVIDER '{name}' (dsfsi | sunbird | mock)")


def get_tts_provider(name: str | None = None):
    name = (name or settings.tts_provider).lower()
    if name in ("simba", "simba-tts", "simba-tts-sot"):
        return SimbaTTS(settings.tts_model_id)
    if name == "sunbird":
        return SunbirdPocketTTS(settings.sunbird_tts_model_id, hf_token=settings.hf_token)
    if name == "mock":
        return MockTTS()
    raise ProviderUnavailable(f"unknown TTS_PROVIDER '{name}' (simba | sunbird | mock)")


def get_llm_provider(name: str | None = None):
    name = (name or settings.llm_provider).lower()
    if name == "mock":
        return MockLLM()
    if name in ("openai", "openai-compatible", "groq", "openrouter", "google"):
        return OpenAICompatLLM(settings.llm_base_url, settings.llm_api_key, settings.llm_model)
    raise ProviderUnavailable(f"unknown LLM_PROVIDER '{name}' (openai-compatible | mock)")
