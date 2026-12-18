"""Provider selection from settings. One place decides what is real and what is mock."""
from __future__ import annotations

from app.config import settings

from .asr_ct2 import CT2WhisperASR
from .asr_dsfsi import DsfsiWhisperASR
from .asr_sunbird import SunbirdASR
from .base import ProviderUnavailable
from .llm_chain import build_chain
from .llm_openai_compat import OpenAICompatLLM
from .mock import MockASR, MockLLM, MockTTS
from .tts_simba import SimbaTTS
from .tts_sunbird import SunbirdPocketTTS


def get_asr_provider(name: str | None = None):
    name = (name or settings.asr_provider).lower()
    if name in ("dsfsi", "whisper", "whisper-small-sot"):
        return DsfsiWhisperASR(settings.asr_model_id)
    if name in ("ct2", "int8", "whisper-ct2"):
        return CT2WhisperASR(settings.asr_model_id)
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


def configured_keys() -> dict:
    """Which providers have a key right now. Missing keys are simply not used."""
    return {
        "groq": settings.groq_api_key,
        "google": settings.google_api_key,
        "openrouter": settings.openrouter_api_key,
        "groq_models": [m.strip() for m in settings.groq_model.split(",") if m.strip()],
        "google_models": [m.strip() for m in settings.google_model.split(",") if m.strip()],
        "openrouter_models": [m.strip() for m in settings.openrouter_model.split(",") if m.strip()],
    }


def get_llm_provider(name: str | None = None):
    name = (name or settings.llm_provider).lower()
    if name == "mock":
        return MockLLM()
    if name == "chain":
        keys = configured_keys()
        if not any(keys[k] for k in ("groq", "google", "openrouter")):
            # Nothing to chain yet. Fall back to the labelled mock so the loop keeps turning,
            # and the warning line plus the amber banner say so on every turn.
            return MockLLM()
        return build_chain(keys)
    if name in ("openai", "openai-compatible", "groq", "openrouter", "google"):
        return OpenAICompatLLM(settings.llm_base_url, settings.llm_api_key, settings.llm_model)
    raise ProviderUnavailable(f"unknown LLM_PROVIDER '{name}' (openai-compatible | mock)")
