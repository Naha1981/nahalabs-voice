"""Sunbird sunflower-pocket-tts-multilingual-6l (CC BY 4.0, gated with automatic approval).

The checkpoint is published for the `pocket-tts` library, not transformers, so this
provider is only usable once pocket-tts is installed and the terms are accepted.
"""
from __future__ import annotations

import importlib
import time
from pathlib import Path

from .base import ProviderUnavailable, TTSResult


class SunbirdPocketTTS:
    name = "sunbird-pocket-tts"
    is_mock = False

    def __init__(self, model_id: str, hf_token: str = "", language: str = "sot"):
        self.model_id = model_id
        self.hf_token = hf_token
        self.language = language
        self._model = None

    def _load(self):
        if self._model is not None:
            return
        if not self.hf_token:
            raise ProviderUnavailable(
                "HF_TOKEN is not set. This model is gated: sign in to Hugging Face, accept the terms "
                f"at https://huggingface.co/{self.model_id} , then set HF_TOKEN."
            )
        try:
            pocket = importlib.import_module("pocket_tts")
        except ImportError as exc:
            raise ProviderUnavailable(
                "the pocket-tts library is not installed; this checkpoint does not load with transformers"
            ) from exc
        loader = getattr(pocket, "load_model", None) or getattr(pocket, "PocketTTS", None)
        if loader is None:
            raise ProviderUnavailable("installed pocket_tts exposes no load_model/PocketTTS entry point")
        self._model = loader(self.model_id, token=self.hf_token)

    def synthesize(self, text: str, out_path: Path, voice: str = "default") -> TTSResult:
        self._load()
        started = time.time()
        try:
            result = self._model.generate(text, language=self.language, speaker=voice)
        except Exception as exc:
            raise ProviderUnavailable(f"sunbird pocket-tts generation failed: {exc}") from exc
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(result, (bytes, bytearray)):
            out_path.write_bytes(bytes(result))
        else:
            import soundfile as sf

            sf.write(str(out_path), result.audio, result.sample_rate)
        import soundfile as sf

        info = sf.info(str(out_path))
        return TTSResult(
            audio_path=out_path,
            sample_rate=int(info.samplerate),
            provider=self.name,
            model=self.model_id,
            is_mock=False,
            voice=voice,
            duration_s=round(info.duration, 2),
            latency_s=round(time.time() - started, 2),
        )
