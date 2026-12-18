"""Audio handling. Every conversion goes through ffmpeg, and files are validated by content."""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.config import settings

ALLOWED_INPUT_FORMATS = {"ogg", "opus", "mp3", "m4a", "aac", "amr", "wav", "mp4", "3gp", "flac", "webm"}


class AudioRejected(ValueError):
    """Raised when an upload is malformed, too large, too long or not audio."""


@dataclass
class AudioInfo:
    path: Path
    duration_s: float
    sample_rate: int
    channels: int
    codec: str
    format_name: str
    size_bytes: int


def probe(path: Path) -> AudioInfo:
    path = Path(path)
    if not path.exists():
        raise AudioRejected(f"audio file missing: {path}")
    size = path.stat().st_size
    if size == 0:
        raise AudioRejected("audio file is empty")
    if size > settings.max_audio_bytes:
        raise AudioRejected(f"audio file too large: {size} bytes > {settings.max_audio_bytes}")
    out = subprocess.run(
        ["ffprobe", "-hide_banner", "-loglevel", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        raise AudioRejected(f"not readable as audio: {out.stderr.strip()[:200]}")
    data = json.loads(out.stdout or "{}")
    streams = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        raise AudioRejected("no audio stream found")
    stream = streams[0]
    fmt = data.get("format", {})
    fmt_name = fmt.get("format_name", "")
    # Validate by container/codec, not by file extension.
    if not any(fmt_name.split(",")[0].startswith(f) or f in fmt_name for f in ALLOWED_INPUT_FORMATS):
        if stream.get("codec_name") not in ALLOWED_INPUT_FORMATS:
            raise AudioRejected(f"unsupported audio container '{fmt_name}'")
    duration = float(fmt.get("duration") or stream.get("duration") or 0.0)
    if duration <= 0:
        raise AudioRejected("audio has no measurable duration")
    if duration > settings.max_audio_seconds:
        raise AudioRejected(f"audio too long: {duration:.1f}s > {settings.max_audio_seconds}s")
    return AudioInfo(
        path=path,
        duration_s=round(duration, 3),
        sample_rate=int(stream.get("sample_rate", 0)),
        channels=int(stream.get("channels", 0)),
        codec=stream.get("codec_name", ""),
        format_name=fmt_name,
        size_bytes=size,
    )


def normalise_for_asr(src: Path, dst: Path) -> Path:
    """WhatsApp audio in (opus/amr/m4a, often 48 kHz mono, often noisy) -> 16 kHz mono PCM."""
    src, dst = Path(src), Path(dst)
    probe(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
         "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)],
        check=True, capture_output=True,
    )
    return dst


def to_whatsapp_voice(wav: Path, dst: Path, bitrate: str = "32k") -> Path:
    """WhatsApp voice notes: OGG container, Opus, mono. 48 kHz keeps Meta's players happy.

    `-application voip` matters: in Opus's default audio mode the SILK speech layer is only
    one of the candidates, and at 32 kbps speech comes out noticeably thinner. voip mode
    commits to SILK, which is the mode Opus itself recommends for 16-40 kbps speech.
    """
    wav, dst = Path(wav), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav),
         "-ac", "1", "-ar", "48000", "-c:a", "libopus", "-b:a", bitrate,
         "-application", "voip", str(dst)],
        check=True, capture_output=True,
    )
    return dst


def concat_wavs(paths: list[Path], dst: Path, gap_s: float = 0.12) -> Path:
    """Join per-sentence renders into one file, with a short gap between them.

    VITS degrades on long multi-clause input, so a long reply is rendered one sentence at
    a time and joined here. Every part comes from the same model, so the format matches and
    the concat demuxer copies the streams instead of re-encoding.
    """
    paths = [Path(x) for x in paths]
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not paths:
        raise ValueError("concat_wavs needs at least one file")
    if len(paths) == 1:
        shutil.copyfile(paths[0], dst)
        return dst
    info = probe(paths[0])
    silence = dst.parent / "_gap.wav"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", f"anullsrc=r={info.sample_rate}:cl=mono",
         "-t", str(gap_s), "-c:a", "pcm_s16le", str(silence)],
        check=True, capture_output=True,
    )
    listing = dst.parent / "_concat.txt"
    lines = []
    for i, path in enumerate(paths):
        lines.append(f"file '{path.resolve()}'")
        if i < len(paths) - 1:
            lines.append(f"file '{silence.resolve()}'")
    listing.write_text("\n".join(lines) + "\n")
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(dst)],
        check=True, capture_output=True,
    )
    return dst
