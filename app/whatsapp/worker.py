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
    AudioAsset, BusinessProfile, ConversationMessage, MessageDeliveryStatus,
    SpeechGenerationRecord, TranscriptionRecord, WhatsAppWebhookEvent, utcnow,
)
from app.pipeline.turn import DEFAULT_BUSINESS, run_turn

log = logging.getLogger("nahalabs.worker")


def _business_for(db: Session, org_id: str) -> dict:
    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.org_id == org_id))
    if profile is None:
        return DEFAULT_BUSINESS
    hours = profile.opening_hours or {}
    info = [f"Business: {profile.display_name or 'unnamed'}"]
    if profile.description:
        info.append(profile.description)
    if profile.address:
        info.append(f"Address: {profile.address}")
    if profile.contact_phone:
        info.append(f"Phone: {profile.contact_phone}")
    if hours:
        info.append("Opening hours: " + "; ".join(f"{k}: {v}" for k, v in hours.items()))
    return {"business_name": profile.display_name or "the business", "business_info": "\n".join(info)}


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
    business = _business_for(db, org_id)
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
        result = run_turn(raw_path, business=business, workdir=workdir, asr=asr, tts=tts, llm=llm)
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
        outbound_id = client.send_audio(payload["from_wa_id"], result.reply_voice)
        db.add(ConversationMessage(
            org_id=org_id, conversation_id=conversation.id, direction="outbound", kind="audio",
            wa_message_id=outbound_id, body=result.reply_text, audio_asset_id=reply_asset.id,
            is_mock=result.uses_mock,
        ))
        conversation.last_message_at = utcnow()
        return {"turn_id": result.turn_id, "transcript": result.transcript,
                "reply_text": result.reply_text, "outbound_id": outbound_id,
                "uses_mock": result.uses_mock, "warnings": result.warnings}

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
        reply = llm.complete([
            {"role": "system", "content": SYSTEM_PROMPT_SOT.format(**business)},
            {"role": "user", "content": text},
        ])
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
