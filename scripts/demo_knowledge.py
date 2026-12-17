"""Show exactly what the language model will be given, from this shop's own records.

  python3 scripts/demo_knowledge.py [audio-file]

Real: ffmpeg, the Sesotho ASR, retrieval over the business's hours, prices, answers and documents.
Mock: the language model, clearly labelled, until a provider is chosen.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.db import session as dbsession
from app.db.models import Organization, RetrievalLog
from app.knowledge import context
from app.pipeline.turn import SYSTEM_PROMPT_SOT, run_turn
from app.providers.mock import MockLLM
from app.providers.registry import get_asr_provider, get_tts_provider


def main() -> int:
    audio = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    with dbsession.session_scope() as db:
        org = db.scalar(select(Organization).order_by(Organization.created_at))
        org_id, name = org.id, org.name

    if audio is None:
        print("usage: demo_knowledge.py <sesotho-voice-note.wav>")
        return 2

    captured: dict = {}

    def context_fn(query: str):
        with dbsession.session_scope() as db:
            ctx = context.build(db, org_id, query)
            db.add(RetrievalLog(org_id=org_id, query=query[:1000], sources=ctx.sources,
                                top_score=max([s.get("score", 0) for s in ctx.sources] or [0])))
            captured["ctx"] = ctx
        return ctx

    result = run_turn(audio, workdir=Path("data/runs/knowledge"), asr=get_asr_provider(),
                      tts=get_tts_provider(), llm=MockLLM(), context_fn=context_fn)
    ctx = captured["ctx"]

    print(f"business: {name}")
    print(f"question heard: {result.transcript}")
    print("\n--- what the agent is told about this business ---")
    print(ctx.text)
    print(f"\nsources kept for traceability ({len(ctx.sources)}):")
    for source in ctx.sources[:8]:
        print(f"  {source['type']:<8} {source['label']}  score={source['score']}")
    print("\n--- the exact prompt the language model receives ---")
    print(SYSTEM_PROMPT_SOT.format(**ctx.as_prompt_dict())[:900])
    print("\n--- reply text (MOCK language model, not a Sesotho model) ---")
    print(result.reply_text)
    for warning in result.warnings:
        print(f"!! {warning}")
    with dbsession.session_scope() as db:
        log = db.scalar(select(RetrievalLog).order_by(RetrievalLog.created_at.desc()))
        print(f"\nretrieval log row written: query={log.query!r} sources={len(log.sources)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
