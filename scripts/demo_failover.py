"""Prove the provider chain: first provider forced to fail, the turn completes on the second.

  python3 scripts/demo_failover.py [audio-file]

Real: ffmpeg, the Sesotho ASR, the Sesotho TTS, the chain logic, the logging and the database rows.
Faked: the two HTTP endpoints (an httpx MockTransport), because no API keys exist yet. The first
provider returns 429 exactly as a spent free tier does; the second returns a Sesotho answer.
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.db import session as dbsession
from app.db.models import LlmCall, Organization
from app.pipeline.turn import run_turn
from app.providers.llm_chain import ChainLink, LLMChain
from app.providers.registry import get_asr_provider, get_tts_provider
from app.whatsapp.worker import _record_llm

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

SECOND_REPLY = ("Lumela! Re butsoe ka Mantaha ho fihla ka Labohlano, ka hora ea borobeli hoseng "
                "ho fihla ka hora ea bohlano mantsiboea. Re ka u thusa ka eng?")


def transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if "groq" in request.url.host:
            return httpx.Response(429, json={"error": {"message": "Rate limit reached for gpt-oss-120b"}})
        return httpx.Response(200, json={
            "choices": [{"message": {"content": SECOND_REPLY}}],
            "usage": {"prompt_tokens": 420, "completion_tokens": 60}})

    return httpx.MockTransport(handler)


def main() -> int:
    audio = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/samples/sesotho-nchlt-clip0.wav")
    if not audio.exists():
        print(f"missing audio: {audio}")
        return 2

    chain = LLMChain([
        ChainLink("groq", "https://api.groq.com/openai/v1", "fake-groq-key", "openai/gpt-oss-120b"),
        ChainLink("google", "https://generativelanguage.googleapis.com/v1beta/openai", "fake-google-key",
                  "gemini-3.1-flash-lite"),
        ChainLink("openrouter", "https://openrouter.ai/api/v1", "fake-openrouter-key",
                  "google/gemma-4-31b-it:free"),
    ], transport=transport())

    print("chain:", " -> ".join(link.label for link in chain.links))
    print("provider 1 is forced to answer 429, exactly as a spent free tier does\n")

    result = run_turn(audio, workdir=Path("data/runs/failover"), asr=get_asr_provider(),
                      tts=get_tts_provider(), llm=chain)
    print(result.summary())
    print()
    print("attempts, in order:")
    for index, attempt in enumerate(result.llm.attempts, start=1):
        print(f"  {index}. {attempt['provider']:<11} {attempt['model']:<26} ok={attempt['ok']!s:<5} "
              f"status={attempt['http_status']} kind={attempt['error_kind'] or '-':<10} {attempt['latency_ms']}ms")
    print(f"\nanswered by: {result.llm.answered_by}  fallback_used={result.llm.fallback_used}")
    print(f"reply text:  {result.reply_text[:90]}...")
    print(f"reply audio: {result.reply_voice}")

    with dbsession.session_scope() as db:
        org = db.scalar(select(Organization).order_by(Organization.created_at))
        if org is not None:
            _record_llm(db, org.id, None, result.turn_id, result.llm)
    with dbsession.session_scope() as db:
        rows = db.scalars(select(LlmCall).order_by(LlmCall.created_at.desc(), LlmCall.attempt_no)).all()
        print(f"\nllm_calls rows written for this turn ({len(rows)}):")
        for row in rows:
            print(f"  attempt {row.attempt_no} {row.provider:<11} ok={row.ok!s:<5} status={row.http_status} "
                  f"kind={row.error_kind or '-'} fallback={row.fallback_used}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
