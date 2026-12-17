"""Sunbird SunflowerASR-51-african-languages (Apache-2.0, gated with automatic approval).

Gated means: a Hugging Face account, signed in, terms accepted on the model page,
and a token in HF_TOKEN. Without that the download returns 401/403 and this provider
raises ProviderUnavailable instead of falling back silently.
"""
from __future__ import annotations

import time
from pathlib import Path

from .base import ASRResult, ProviderUnavailable


class SunbirdASR:
    name = "sunbird-sunflower-asr"
    is_mock = False

    def __init__(self, model_id: str, hf_token: str = "", threads: int = 2):
        self.model_id = model_id
        self.hf_token = hf_token
        self.threads = threads
        self._proc = None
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
            import torch
            from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
        except ImportError as exc:  # pragma: no cover
            raise ProviderUnavailable(f"torch/transformers not installed: {exc}") from exc
        torch.set_num_threads(self.threads)
        try:
            self._proc = AutoProcessor.from_pretrained(self.model_id, token=self.hf_token)
            self._model = AutoModelForSpeechSeq2Seq.from_pretrained(
                self.model_id, token=self.hf_token, dtype=torch.float32
            )
        except Exception as exc:  # gated download failures land here
            raise ProviderUnavailable(f"cannot load gated model {self.model_id}: {exc}") from exc
        self._model.eval()

    def transcribe(self, audio_path: Path, language: str = "sot") -> ASRResult:
        self._load()
        import soundfile as sf
        import torch

        audio, sr = sf.read(str(audio_path), dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        inputs = self._proc(audio, sampling_rate=sr, return_tensors="pt")
        started = time.time()
        with torch.no_grad():
            ids = self._model.generate(inputs.input_features, max_new_tokens=200)
        latency = time.time() - started
        text = self._proc.batch_decode(ids, skip_special_tokens=True)[0].strip()
        return ASRResult(
            text=text,
            provider=self.name,
            model=self.model_id,
            is_mock=False,
            language=language,
            duration_s=round(len(audio) / sr, 2),
            latency_s=round(latency, 2),
        )
