"""A real turn against the live provider chain. Needs real API keys in the environment.

  GROQ_API_KEY=... python3 scripts/live_turn.py /path/to/sesotho.wav

Real: the audio handling, the Sesotho ASR, the HTTP call to the provider, the Sesotho TTS.
No mock is used here. If a provider refuses, the chain moves on and says which one answered.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import session as dbsession
from app.db.models import Organization
from app.knowledge import context as knowledge
from app.pipeline.turn import run_turn
from app.providers.llm_chain import build_chain
from app.providers.registry import get_asr_provider, get_tts_provider

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")


def main() -> int:
    audio = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/samples/sesotho-nchlt-clip0.wav")
    keys = {
        "groq": os.environ.get("GROQ_API_KEY", ""),
        "google": os.environ.get("GOOGLE_API_KEY", ""),
        "openrouter": os.environ.get("OPENROUTER_API_KEY", ""),
        "groq_models": [m for m in os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b").split(",") if m],
        "google_models": [m for m in os.environ.get("GOOGLE_MODEL", "gemini-3.1-flash-lite").split(",") if m],
        "openrouter_models": [m for m in os.environ.get("OPENROUTER_MODEL", "google/gemma-4-31b-it:free").split(",") if m],
    }
    configured = [name for name in ("groq", "google", "openrouter") if keys[name]]
    if not configured:
        print("no provider key in the environment: nothing live to call")
        return 2
    print("providers with a key:", ", ".join(configured))
    chain = build_chain(keys)

    # If the database holds a business, answer from its own records, as production does.
    context_fn = None
    with dbsession.session_scope() as db:
        org = db.scalar(select(Organization).order_by(Organization.created_at))
        if org is not None:
            org_id, org_name = org.id, org.name
            print(f"answering as: {org_name}")

            def context_fn(query):
                with dbsession.session_scope() as inner:
                    return knowledge.build(inner, org_id, query)

    result = run_turn(audio, workdir=Path("data/runs/live"), asr=get_asr_provider(),
                      tts=get_tts_provider(), llm=chain, context_fn=context_fn)
    print()
    print(result.summary())
    print()
    for index, attempt in enumerate(result.llm.attempts, start=1):
        print(f"  {index}. {attempt['provider']:<11} {attempt['model']:<26} ok={attempt['ok']!s:<5} "
              f"status={attempt['http_status']} kind={attempt['error_kind'] or '-'} {attempt['latency_ms']}ms")
    print(f"\nanswered by {result.llm.answered_by}  fallback_used={result.llm.fallback_used}")
    print(f"reply text (Sesotho, live model): {result.reply_text}")
    print(f"reply audio: {result.reply_voice}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
