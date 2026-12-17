"""Mock providers.

Every mock result carries is_mock=True and the provider name starts with "mock-".
The pipeline refuses to present mock output as real Sesotho model output, and the
API/dashboard surface the flag. A mock never silently stands in for a real model.
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

from .base import ASRResult, LLMResult, TTSResult

MOCK_BANNER = "MOCK PROVIDER - NOT REAL SESOTHO MODEL OUTPUT"

# Fixed text used only when a mock is explicitly selected.
MOCK_TRANSCRIPT = "Lumela, le butsoe neng kajeno?"
MOCK_REPLY = (
    "Lumela! Re butsoe ka Mantaha ho fihla ka Labohlano, ka hora ea borobeli hoseng "
    "ho fihla ka hora ea bohlano mantsiboea. Re ka u thusa ka eng?"
)


class MockASR:
    name = "mock-asr"
    is_mock = True
    model_id = "mock-asr/not-a-model"

    def __init__(self, text: str = MOCK_TRANSCRIPT):
        self.text = text

    def transcribe(self, audio_path: Path, language: str = "sot") -> ASRResult:
        started = time.time()
        return ASRResult(
            text=self.text,
            provider=self.name,
            model=self.model_id,
            is_mock=True,
            language=language,
            duration_s=0.0,
            latency_s=round(time.time() - started, 3),
            confidence=None,
        )


class MockTTS:
    """Writes a 440 Hz tone so downstream audio handling can still be tested."""

    name = "mock-tts"
    is_mock = True
    model_id = "mock-tts/not-a-model"

    def synthesize(self, text: str, out_path: Path, voice: str = "default") -> TTSResult:
        started = time.time()
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        seconds = max(1.0, min(6.0, len(text) / 20.0))
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
             "-i", f"sine=frequency=440:duration={seconds:.2f}", "-ar", "16000", "-ac", "1", str(out_path)],
            check=True,
        )
        return TTSResult(
            audio_path=out_path,
            sample_rate=16000,
            provider=self.name,
            model=self.model_id,
            is_mock=True,
            voice=voice,
            duration_s=round(seconds, 2),
            latency_s=round(time.time() - started, 3),
        )


class MockLLM:
    name = "mock-llm"
    is_mock = True
    model_id = "mock-llm/not-a-model"

    def __init__(self, reply: str = MOCK_REPLY):
        self.reply = reply

    def complete(self, messages: list[dict], max_tokens: int = 400, temperature: float = 0.3) -> LLMResult:
        started = time.time()
        return LLMResult(
            text=self.reply,
            provider=self.name,
            model=self.model_id,
            is_mock=True,
            latency_s=round(time.time() - started, 3),
            usage={"prompt_tokens": 0, "completion_tokens": 0},
        )
