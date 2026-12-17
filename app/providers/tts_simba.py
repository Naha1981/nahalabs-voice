"""Real Sesotho TTS: UBC-NLP/Simba-TTS-sot (CC BY 4.0, ungated, CPU, MMS-TTS/VITS)."""
from __future__ import annotations

import time
from pathlib import Path

from .base import ProviderUnavailable, TTSResult


class SimbaTTS:
    name = "simba-tts-sot"
    is_mock = False

    def __init__(self, model_id: str = "UBC-NLP/Simba-TTS-sot", threads: int = 1):
        self.model_id = model_id
        self.threads = threads
        self._tok = None
        self._model = None

    def _load(self):
        if self._model is not None:
            return
        try:
            import torch
            from transformers import AutoTokenizer, VitsModel
        except ImportError as exc:  # pragma: no cover
            raise ProviderUnavailable(f"torch/transformers not installed: {exc}") from exc
        torch.set_num_threads(self.threads)
        self._tok = AutoTokenizer.from_pretrained(self.model_id)
        self._model = VitsModel.from_pretrained(self.model_id)
        self._model.eval()

    def synthesize(self, text: str, out_path: Path, voice: str = "default") -> TTSResult:
        self._load()
        import soundfile as sf
        import torch

        if voice not in ("default", "", None):
            # Single-speaker checkpoint: refuse rather than pretend a voice was applied.
            raise ProviderUnavailable(
                f"{self.model_id} is a single-speaker checkpoint; voice '{voice}' is not available"
            )
        inputs = self._tok(text, return_tensors="pt")
        started = time.time()
        with torch.no_grad():
            waveform = self._model(**inputs).waveform[0].numpy()
        latency = time.time() - started
        sr = int(self._model.config.sampling_rate)
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(out_path), waveform, sr)
        return TTSResult(
            audio_path=out_path,
            sample_rate=sr,
            provider=self.name,
            model=self.model_id,
            is_mock=False,
            voice="default",
            duration_s=round(len(waveform) / sr, 2),
            latency_s=round(latency, 2),
        )
