"""Pipeline plumbing, proven with the labelled mock providers (fast, no model download)."""
from pathlib import Path

from app.audio import ffmpeg
from app.pipeline.turn import run_turn
from app.providers.mock import MockASR, MockLLM, MockTTS


def test_mock_turn_produces_labelled_output(tmp_path):
    input_wav = MockTTS().synthesize("test input", tmp_path / "input.wav").audio_path
    result = run_turn(input_wav, workdir=tmp_path / "run",
                      asr=MockASR(), tts=MockTTS(), llm=MockLLM())
    assert result.uses_mock is True
    assert result.transcript == "Lumela, le butsoe neng kajeno?"
    assert result.reply_text
    assert Path(result.reply_voice).exists()
    info = ffmpeg.probe(Path(result.reply_voice))
    assert info.codec == "opus"
    assert any("MOCK provider" in w for w in result.warnings)
    assert "mock-llm" in result.summary()


def test_empty_llm_reply_is_flagged(tmp_path):
    class SilentLLM(MockLLM):
        def complete(self, messages, max_tokens=400, temperature=0.3):
            out = super().complete(messages, max_tokens, temperature)
            out.text = ""
            return out

    input_wav = MockTTS().synthesize("x", tmp_path / "in.wav").audio_path
    result = run_turn(input_wav, workdir=tmp_path / "run2", asr=MockASR(), tts=MockTTS(), llm=SilentLLM())
    assert any("empty text" in w for w in result.warnings)
