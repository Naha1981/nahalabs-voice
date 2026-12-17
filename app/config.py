"""Settings read from the environment. Nothing secret is ever hardcoded."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    # Speech providers: dsfsi | sunbird | mock
    asr_provider: str = field(default_factory=lambda: _env("ASR_PROVIDER", "dsfsi"))
    tts_provider: str = field(default_factory=lambda: _env("TTS_PROVIDER", "simba"))
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "chain"))

    asr_model_id: str = field(default_factory=lambda: _env("ASR_MODEL_ID", "dsfsi-anv/whisper-small-anv-sot"))
    tts_model_id: str = field(default_factory=lambda: _env("TTS_MODEL_ID", "UBC-NLP/Simba-TTS-sot"))
    sunbird_asr_model_id: str = field(
        default_factory=lambda: _env("SUNBIRD_ASR_MODEL_ID", "Sunbird/SunflowerASR-51-african-languages")
    )
    sunbird_tts_model_id: str = field(
        default_factory=lambda: _env("SUNBIRD_TTS_MODEL_ID", "Sunbird/sunflower-pocket-tts-multilingual-6l")
    )

    hf_token: str = field(default_factory=lambda: _env("HF_TOKEN"))
    # Language-model chain. Keys are read here and never leave the server.
    groq_api_key: str = field(default_factory=lambda: _env("GROQ_API_KEY"))
    groq_model: str = field(default_factory=lambda: _env("GROQ_MODEL", "openai/gpt-oss-120b"))
    google_api_key: str = field(default_factory=lambda: _env("GOOGLE_API_KEY"))
    google_model: str = field(default_factory=lambda: _env("GOOGLE_MODEL", "gemini-3.1-flash-lite"))
    openrouter_api_key: str = field(default_factory=lambda: _env("OPENROUTER_API_KEY"))
    openrouter_model: str = field(default_factory=lambda: _env("OPENROUTER_MODEL", "google/gemma-4-31b-it:free"))

    llm_base_url: str = field(default_factory=lambda: _env("LLM_BASE_URL"))
    llm_api_key: str = field(default_factory=lambda: _env("LLM_API_KEY"))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL"))

    # WhatsApp Cloud API
    whatsapp_access_token: str = field(default_factory=lambda: _env("WHATSAPP_ACCESS_TOKEN"))
    whatsapp_phone_number_id: str = field(default_factory=lambda: _env("WHATSAPP_PHONE_NUMBER_ID"))
    whatsapp_business_account_id: str = field(default_factory=lambda: _env("WHATSAPP_BUSINESS_ACCOUNT_ID"))
    whatsapp_verify_token: str = field(default_factory=lambda: _env("WHATSAPP_VERIFY_TOKEN"))
    meta_app_secret: str = field(default_factory=lambda: _env("META_APP_SECRET"))
    graph_version: str = field(default_factory=lambda: _env("META_GRAPH_API_VERSION", "v21.0"))
    graph_base_url: str = field(default_factory=lambda: _env("META_GRAPH_BASE_URL", "https://graph.facebook.com"))

    # Limits (spec: configurable size and duration limits)
    max_audio_bytes: int = field(default_factory=lambda: int(_env("MAX_AUDIO_BYTES", str(16 * 1024 * 1024))))
    max_audio_seconds: float = field(default_factory=lambda: float(_env("MAX_AUDIO_SECONDS", "120")))

    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///./data/nahalabs_voice.db"))
    media_dir: Path = field(default_factory=lambda: Path(_env("MEDIA_DIR", "./data/media")))
    retention_hours: int = field(default_factory=lambda: int(_env("AUDIO_RETENTION_HOURS", "24")))
    cookie_secure: bool = field(default_factory=lambda: _env("COOKIE_SECURE", "false").lower() == "true")

    @property
    def whatsapp_configured(self) -> bool:
        return bool(self.whatsapp_access_token and self.whatsapp_phone_number_id and self.meta_app_secret)


settings = Settings()
settings.media_dir.mkdir(parents=True, exist_ok=True)
