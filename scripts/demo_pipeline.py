"""Prove the pipeline end to end on a real Sesotho voice clip.

  python3 scripts/demo_pipeline.py /tmp/voice/wav/clip0.wav

Prints every stage, the provider behind it, whether it was a mock, and the timings.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipeline.turn import run_turn


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: demo_pipeline.py <audio-file> [out-dir]")
        return 2
    audio = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("data/runs") / audio.stem
    result = run_turn(audio, workdir=out)
    print(result.summary())
    print()
    print("input   ", result.input_audio, "(real Sesotho speaker, NCHLT corpus, cc-by-4.0)")
    print("voice   ", result.reply_voice)
    meta = {
        "turn_id": result.turn_id,
        "transcript": result.transcript,
        "reply_text": result.reply_text,
        "asr": {"provider": result.asr.provider, "model": result.asr.model, "is_mock": result.asr.is_mock},
        "llm": {"provider": result.llm.provider, "model": result.llm.model, "is_mock": result.llm.is_mock},
        "tts": {"provider": result.tts.provider, "model": result.tts.model, "is_mock": result.tts.is_mock,
                "duration_s": result.tts.duration_s, "sample_rate": result.tts.sample_rate},
        "timings": result.timings,
        "warnings": result.warnings,
    }
    (out / "turn.json").parent.mkdir(parents=True, exist_ok=True)
    (out / "turn.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print("manifest", out / "turn.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
