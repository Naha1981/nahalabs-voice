"""Real Sesotho ASR: dsfsi-anv/whisper-small-anv-sot (Apache-2.0, ungated, CPU).

Whisper has no Sesotho language token at all, so no language is forced here.
Passing language="so" sets the Somali token and the output turns into Arabic script;
that mistake was observed in testing and is why this provider sets only the task.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import soundfile as sf

from .base import ASRResult, ProviderUnavailable


class DsfsiWhisperASR:
    name = "dsfsi-whisper-small-sot"
    is_mock = False

    def __init__(self, model_id: str = "dsfsi-anv/whisper-small-anv-sot", threads: int = 1):
        self.model_id = model_id
        self.threads = threads
        self._proc = None
        self._model = None

    def _load(self):
        if self._model is not None:
            return
        try:
            import torch
            from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
        except ImportError as exc:  # pragma: no cover
            raise ProviderUnavailable(f"torch/transformers not installed: {exc}") from exc
        torch.set_num_threads(self.threads)
        self._proc = AutoProcessor.from_pretrained(self.model_id)
        self._model = AutoModelForSpeechSeq2Seq.from_pretrained(self.model_id, dtype=torch.float32)
        self._model.eval()

    def transcribe(self, audio_path: Path, language: str = "sot") -> ASRResult:
        self._load()
        import torch

        audio, sr = sf.read(str(audio_path), dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        duration = len(audio) / sr
        inputs = self._proc(audio, sampling_rate=sr, return_tensors="pt")
        started = time.time()
        with torch.no_grad():
            ids = self._model.generate(inputs.input_features, task="transcribe", max_new_tokens=200)
        latency = time.time() - started
        text = self._proc.batch_decode(ids, skip_special_tokens=True)[0].strip()
        return ASRResult(
            text=text,
            provider=self.name,
            model=self.model_id,
            is_mock=False,
            language=language,
            duration_s=round(duration, 2),
            latency_s=round(latency, 2),
        )
