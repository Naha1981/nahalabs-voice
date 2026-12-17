import subprocess
from pathlib import Path

import pytest

from app.audio import ffmpeg


def _tone(path: Path, seconds: float = 1.0, rate: int = 16000) -> Path:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", f"sine=frequency=300:duration={seconds}", "-ar", str(rate), "-ac", "1", str(path)],
                   check=True)
    return path


def test_probe_reads_real_audio(tmp_path):
    info = ffmpeg.probe(_tone(tmp_path / "a.wav"))
    assert info.duration_s == pytest.approx(1.0, abs=0.1)
    assert info.sample_rate == 16000


def test_normalise_converts_to_16k_mono(tmp_path):
    src = _tone(tmp_path / "in.wav", 1.0, 48000)
    out = ffmpeg.normalise_for_asr(src, tmp_path / "out.wav")
    info = ffmpeg.probe(out)
    assert info.sample_rate == 16000
    assert info.channels == 1


def test_whatsapp_format_is_opus_in_ogg(tmp_path):
    wav = _tone(tmp_path / "reply.wav", 1.0)
    ogg = ffmpeg.to_whatsapp_voice(wav, tmp_path / "reply.ogg")
    info = ffmpeg.probe(ogg)
    assert info.codec == "opus"
    assert "ogg" in info.format_name


def test_non_audio_file_is_rejected(tmp_path):
    bad = tmp_path / "notaudio.ogg"
    bad.write_text("this is not audio")
    with pytest.raises(ffmpeg.AudioRejected):
        ffmpeg.probe(bad)


def test_oversized_file_is_rejected(tmp_path, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "max_audio_bytes", 100)
    path = _tone(tmp_path / "big.wav", 2.0)
    with pytest.raises(ffmpeg.AudioRejected):
        ffmpeg.probe(path)


def test_too_long_audio_is_rejected(tmp_path, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "max_audio_seconds", 0.5)
    path = _tone(tmp_path / "long.wav", 2.0)
    with pytest.raises(ffmpeg.AudioRejected):
        ffmpeg.probe(path)
