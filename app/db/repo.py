"""Tenant-scoped data access.

Every read and write here takes an org_id. Nothing returns rows across tenants.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (
    AuditLog, Conversation, ConversationMessage, Customer, Job, Organization,
    WhatsAppAccount, WhatsAppWebhookEvent, utcnow,
)


class TenantViolation(RuntimeError):
    """Raised when a caller tries to touch a row that belongs to another tenant."""


def audit(db: Session, org_id: str | None, actor: str, action: str, target: str = "", detail: str = "") -> None:
    db.add(AuditLog(org_id=org_id, actor=actor, action=action, target=target, detail=detail))


def resolve_tenant(db: Session, phone_number_id: str) -> tuple[Organization, WhatsAppAccount] | None:
    """Map an incoming webhook to its business. Unknown numbers are dropped, never guessed."""
    account = db.scalar(select(WhatsAppAccount).where(WhatsAppAccount.phone_number_id == phone_number_id))
    if account is None:
        return None
    org = db.get(Organization, account.org_id)
    if org is None or org.status != "active":
        return None
    return org, account


def ensure_customer(db: Session, org_id: str, wa_id: str, profile_name: str = "") -> Customer:
    customer = db.scalar(select(Customer).where(Customer.org_id == org_id, Customer.wa_id == wa_id))
    if customer is None:
        customer = Customer(org_id=org_id, wa_id=wa_id, profile_name=profile_name)
        db.add(customer)
        db.flush()
    elif profile_name and not customer.profile_name:
        customer.profile_name = profile_name
    customer.last_seen_at = utcnow()
    return customer


def get_or_create_conversation(db: Session, org_id: str, customer_id: str) -> Conversation:
    conversation = db.scalar(
        select(Conversation)
        .where(Conversation.org_id == org_id, Conversation.customer_id == customer_id,
               Conversation.status != "closed")
        .order_by(Conversation.created_at.desc())
    )
    if conversation is None:
        conversation = Conversation(org_id=org_id, customer_id=customer_id)
        db.add(conversation)
        db.flush()
    return conversation


def get_conversation(db: Session, org_id: str, conversation_id: str) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.org_id != org_id:
        raise TenantViolation("conversation not found for this organisation")
    return conversation


def record_webhook_event(db: Session, wa_message_id: str, event_kind: str, payload: dict,
                         org_id: str | None) -> tuple[WhatsAppWebhookEvent, bool]:
    """Insert the event, or report it as a duplicate. This is the deduplication gate."""
    existing = db.scalar(select(WhatsAppWebhookEvent).where(WhatsAppWebhookEvent.wa_message_id == wa_message_id))
    if existing is not None:
        return existing, False
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    event = WhatsAppWebhookEvent(
        org_id=org_id, wa_message_id=wa_message_id, event_kind=event_kind,
        payload_hash=digest, payload=payload, status="received",
    )
    db.add(event)
    try:
        db.flush()
    except Exception:
        db.rollback()
        existing = db.scalar(
            select(WhatsAppWebhookEvent).where(WhatsAppWebhookEvent.wa_message_id == wa_message_id)
        )
        return existing, False
    return event, True


def enqueue(db: Session, kind: str, payload: dict, org_id: str | None, run_after: datetime | None = None) -> Job:
    job = Job(org_id=org_id, kind=kind, payload=payload, run_after=run_after or utcnow())
    db.add(job)
    db.flush()
    return job


def claim_job(db: Session) -> Job | None:
    job = db.scalar(
        select(Job).where(Job.status == "queued", Job.run_after <= utcnow()).order_by(Job.created_at).limit(1)
    )
    if job is None:
        return None
    job.status = "running"
    job.attempts += 1
    db.flush()
    return job


def finish_job(db: Session, job: Job, error: str = "") -> None:
    if error:
        job.last_error = error
        if job.attempts >= job.max_attempts:
            job.status = "failed"
        else:
            job.status = "queued"
            job.run_after = utcnow() + timedelta(seconds=min(300, 5 * 2 ** job.attempts))
    else:
        job.status = "done"


def list_conversations(db: Session, org_id: str, limit: int = 50) -> list[Conversation]:
    return list(db.scalars(
        select(Conversation).where(Conversation.org_id == org_id)
        .order_by(Conversation.created_at.desc()).limit(limit)
    ))


def list_messages(db: Session, org_id: str, conversation_id: str, limit: int = 100) -> list[ConversationMessage]:
    return list(db.scalars(
        select(ConversationMessage)
        .where(ConversationMessage.org_id == org_id, ConversationMessage.conversation_id == conversation_id)
        .order_by(ConversationMessage.created_at).limit(limit)
    ))
