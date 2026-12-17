"""Background processing. The webhook only queues; everything heavy happens here."""
from __future__ import annotations

import hashlib
import logging
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audio import ffmpeg
from app.config import settings
from app.db import repo
from app.db.models import (
    AudioAsset, ConversationMessage, LlmCall, MessageDeliveryStatus, RetrievalLog,
    SpeechGenerationRecord, TranscriptionRecord, WhatsAppWebhookEvent, utcnow,
)
from app.knowledge import context as knowledge
from app.pipeline.turn import DEFAULT_BUSINESS, run_turn

log = logging.getLogger("nahalabs.worker")


def _context_fn(db: Session, org_id: str, conversation_id: str):
    """Answers come from this business's own knowledge, and every retrieval is logged."""

    def build(query: str):
        ctx = knowledge.build(db, org_id, query)
        db.add(RetrievalLog(
            org_id=org_id, conversation_id=conversation_id, query=query[:1000],
            sources=ctx.sources, top_score=max([s.get("score", 0) for s in ctx.sources] or [0]),
        ))
        return ctx

    return build


def _record_llm(db: Session, org_id: str, conversation_id: str, turn_id: str, result) -> None:
    """Persist every provider attempt, so a fallback is a fact in the database, not a claim."""
    attempts = getattr(result, "attempts", None) or []
    if not attempts:
        db.add(LlmCall(org_id=org_id, conversation_id=conversation_id, turn_id=turn_id,
                       attempt_no=1, provider=result.provider, model=result.model, ok=True,
                       latency_ms=int((result.latency_s or 0) * 1000), fallback_used=False,
                       detail="single provider, no chain in use"))
        return
    for index, attempt in enumerate(attempts, start=1):
        db.add(LlmCall(
            org_id=org_id, conversation_id=conversation_id, turn_id=turn_id, attempt_no=index,
            provider=attempt.get("provider", ""), model=attempt.get("model", ""),
            ok=bool(attempt.get("ok")), latency_ms=int(attempt.get("latency_ms") or 0),
            http_status=attempt.get("http_status"), error_kind=attempt.get("error_kind", "") or "",
            fallback_used=index > 1, detail=(attempt.get("detail") or "")[:400],
        ))


def _save_asset(db: Session, org_id: str, conversation_id: str, purpose: str, path: Path,
                mime: str, duration: float, size: int) -> AudioAsset:
    asset = AudioAsset(
        org_id=org_id, conversation_id=conversation_id, purpose=purpose, path=str(path),
        mime_type=mime, duration_s=duration, size_bytes=size,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        retained_until=utcnow() + timedelta(hours=settings.retention_hours),
    )
    db.add(asset)
    db.flush()
    return asset


def process_message(db: Session, payload: dict, client, asr=None, tts=None, llm=None) -> dict:
    tenant = repo.resolve_tenant(db, payload.get("phone_number_id", ""))
    if tenant is None:
        raise RuntimeError("webhook could not be routed to a tenant")
    org, _account = tenant
    org_id = org.id

    customer = repo.ensure_customer(db, org_id, payload["from_wa_id"], payload.get("profile_name", ""))
    conversation = repo.get_or_create_conversation(db, org_id, customer.id)
    workdir = settings.media_dir / org_id / conversation.id
    workdir.mkdir(parents=True, exist_ok=True)

    if payload.get("kind") == "audio":
        data, mime = client.download_media(payload["media_id"])
        raw_path = workdir / f"{payload['wa_message_id']}.ogg"
        raw_path.write_bytes(data)
        info = ffmpeg.probe(raw_path)  # validates type, size and duration before any model runs
        inbound_asset = _save_asset(db, org_id, conversation.id, "inbound", raw_path,
                                    mime or "audio/ogg", info.duration_s, info.size_bytes)
        db.add(ConversationMessage(
            org_id=org_id, conversation_id=conversation.id, direction="inbound", kind="audio",
            wa_message_id=payload["wa_message_id"], audio_asset_id=inbound_asset.id,
        ))
        db.flush()
        result = run_turn(raw_path, workdir=workdir, asr=asr, tts=tts, llm=llm,
                          context_fn=_context_fn(db, org_id, conversation.id))
        db.add(TranscriptionRecord(
            org_id=org_id, audio_asset_id=inbound_asset.id, provider=result.asr.provider,
            model=result.asr.model, text=result.transcript, latency_s=result.asr.latency_s,
            is_mock=result.asr.is_mock, confidence=result.asr.confidence,
        ))
        reply_asset = _save_asset(db, org_id, conversation.id, "reply", result.reply_voice,
                                  "audio/ogg", ffmpeg.probe(result.reply_voice).duration_s,
                                  result.reply_voice.stat().st_size)
        db.add(SpeechGenerationRecord(
            org_id=org_id, audio_asset_id=reply_asset.id, text=result.reply_text,
            provider=result.tts.provider, model=result.tts.model, voice=result.tts.voice,
            duration_s=result.tts.duration_s, latency_s=result.tts.latency_s, is_mock=result.tts.is_mock,
        ))
        _record_llm(db, org_id, conversation.id, result.turn_id, result.llm)
        outbound_id = client.send_audio(payload["from_wa_id"], result.reply_voice)
        db.add(ConversationMessage(
            org_id=org_id, conversation_id=conversation.id, direction="outbound", kind="audio",
            wa_message_id=outbound_id, body=result.reply_text, audio_asset_id=reply_asset.id,
            is_mock=result.uses_mock,
        ))
        conversation.last_message_at = utcnow()
        return {"turn_id": result.turn_id, "transcript": result.transcript,
                "reply_text": result.reply_text, "outbound_id": outbound_id,
                "uses_mock": result.uses_mock, "warnings": result.warnings,
                "sources": result.sources}

    if payload.get("kind") == "text":
        text = payload.get("text", "")
        db.add(ConversationMessage(
            org_id=org_id, conversation_id=conversation.id, direction="inbound", kind="text",
            wa_message_id=payload["wa_message_id"], body=text,
        ))
        db.flush()
        from app.pipeline.turn import SYSTEM_PROMPT_SOT
        from app.providers.registry import get_llm_provider

        llm = llm or get_llm_provider()
        ctx = _context_fn(db, org_id, conversation.id)(text)
        reply = llm.complete([
            {"role": "system", "content": SYSTEM_PROMPT_SOT.format(**ctx.as_prompt_dict())},
            {"role": "user", "content": text},
        ])
        _record_llm(db, org_id, conversation.id, "", reply)
        outbound_id = client.send_text(payload["from_wa_id"], reply.text)
        db.add(ConversationMessage(
            org_id=org_id, conversation_id=conversation.id, direction="outbound", kind="text",
            wa_message_id=outbound_id, body=reply.text, is_mock=reply.is_mock,
        ))
        conversation.last_message_at = utcnow()
        return {"reply_text": reply.text, "outbound_id": outbound_id, "uses_mock": reply.is_mock}

    # Unsupported attachment: record it, let a human see it, never guess.
    db.add(ConversationMessage(
        org_id=org_id, conversation_id=conversation.id, direction="inbound", kind="status",
        wa_message_id=payload["wa_message_id"], body="unsupported attachment type",
    ))
    return {"unsupported": True}


def process_status(db: Session, payload: dict) -> dict:
    db.add(MessageDeliveryStatus(
        wa_message_id=payload["wa_message_id"], status=payload["status"],
        recipient=payload.get("recipient", ""), error_code=payload.get("error_code", ""),
        error_title=payload.get("error_title", ""),
    ))
    return {"status": payload["status"]}


def run_once(db: Session, client, asr=None, tts=None, llm=None) -> dict | None:
    """Claim one queued job and run it. Returns a short result, or None when the queue is empty."""
    job = repo.claim_job(db)
    if job is None:
        return None
    payload = dict(job.payload or {})
    payload["org_id"] = job.org_id
    event = None
    if job.kind in ("process_message", "record_status"):
        event = db.scalar(select(WhatsAppWebhookEvent).where(
            WhatsAppWebhookEvent.wa_message_id == payload.get("wa_message_id")
        ))
    try:
        if job.kind == "process_message":
            result = process_message(db, payload, client, asr=asr, tts=tts, llm=llm)
            if event is not None:
                event.status = "processed"
        elif job.kind == "record_status":
            result = process_status(db, payload)
            if event is not None:
                event.status = "processed"
        else:
            raise RuntimeError(f"unknown job kind '{job.kind}'")
        repo.finish_job(db, job)
        db.flush()
        return {"job_id": job.id, "kind": job.kind, "status": job.status, **result}
    except Exception as exc:  # a failed turn is recorded, never swallowed
        log.exception("job %s failed", job.id)
        if event is not None:
            event.status = "failed"
            event.last_error = str(exc)[:500]
            event.attempts += 1
        repo.finish_job(db, job, error=f"{type(exc).__name__}: {exc}")
        db.flush()
        return {"job_id": job.id, "kind": job.kind, "status": job.status, "error": str(exc)}
